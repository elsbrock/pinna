//! The audio of the last wakes, kept in memory for a download (ADR 0051).
//!
//! Off until someone turns it on, for [`KEEP`] at most. `capture_loop` hands
//! over the frames that the detector gets and says when it decided; the Brain
//! says whether the wake started a request, which is what lights the ring. A
//! clip is kept only when both did. Nothing is written to storage: turning it
//! off, or a restart, leaves nothing.
//!
//! Not to be confused with the wake word audio that Home Assistant checks
//! (ADR 0049), which is the pre-roll of one request (`mic.rs`).

use std::collections::VecDeque;
use std::sync::Mutex;
use std::sync::atomic::{AtomicBool, Ordering};
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

use bytes::Bytes;
use pinna_audio::capture::Frame;
use pinna_audio::dsp::FRAME_SAMPLES;
use pinna_wakeword::BLOCK_SAMPLES;
use tokio::sync::watch;

/// How long it stays on, and how old a clip gets.
pub const KEEP: Duration = Duration::from_secs(7 * 24 * 3600);
/// Clips kept at once; the oldest goes first. All of them fit in one Connect
/// message of 4 MiB.
pub const MAX_CLIPS: usize = 20;
const FRAMES_PER_BLOCK: usize = BLOCK_SAMPLES / FRAME_SAMPLES;
/// Up to the decision: 38 of the detector's blocks, 3.04 s. The classifier and
/// the rule of three blocks reach back about 2.1 s.
pub const BEFORE_FRAMES: usize = 38 * FRAMES_PER_BLOCK;
/// After the decision: 1 s.
pub const AFTER_FRAMES: usize = 50;
/// Frames after the decision within which the Brain must have started the
/// request (3 s). The group's window (ADR 0026) is 200 ms.
const DECIDE_FRAMES: usize = 150;

/// One kept wake.
#[derive(Clone, Debug)]
pub struct Clip {
    pub info: Info,
    /// When its last second was complete.
    pub done: Instant,
    /// How many samples come up to the decision.
    pub decision_sample: u32,
    /// 16 kHz mono, signed 16-bit little-endian.
    pub pcm: Bytes,
}

/// A kept wake without its audio, as the API lists it.
#[derive(Clone, Debug, PartialEq)]
pub struct Info {
    pub unix_ms: u64,
    /// The wake word's id and phrase.
    pub id: String,
    pub phrase: String,
    pub score: f32,
}

/// What the Brain and the API show.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct View {
    pub switch: Switch,
    /// Oldest first.
    pub clips: Vec<Info>,
}

impl View {
    #[cfg(test)]
    pub fn on(&self) -> bool {
        self.switch != Switch::Off
    }
}

#[derive(Clone, Copy, Debug, Default, PartialEq)]
pub enum Switch {
    #[default]
    Off,
    /// On before a restart, until this Unix time in seconds. Nothing is kept
    /// until the clock can be trusted.
    Waiting(u64),
    On {
        until: Instant,
        /// The same end as Unix seconds, for after a restart.
        until_unix: u64,
    },
}

impl Switch {
    /// The end as Unix seconds, which the settings keep; `None` while off.
    pub fn until_unix(self) -> Option<u64> {
        match self {
            Self::Off => None,
            Self::Waiting(until) => Some(until),
            Self::On { until_unix, .. } => Some(until_unix),
        }
    }
}

/// A detection whose clip isn't complete, or whose request hasn't started.
struct Pending {
    info: Info,
    frames: Vec<Frame>,
    /// Frames up to the decision.
    before: usize,
    /// Frames since the decision.
    since: usize,
    /// The request started.
    confirmed: bool,
}

impl Pending {
    fn complete(&self) -> bool {
        self.frames.len() == self.before + AFTER_FRAMES
    }

    fn clip(self, done: Instant) -> Clip {
        let mut pcm = Vec::with_capacity(self.frames.len() * FRAME_SAMPLES * 2);
        for sample in self.frames.iter().flatten() {
            pcm.extend_from_slice(&sample.to_le_bytes());
        }
        Clip {
            info: self.info,
            done,
            decision_sample: (self.before * FRAME_SAMPLES) as u32,
            pcm: pcm.into(),
        }
    }
}

#[derive(Default)]
struct Inner {
    switch: Switch,
    /// What the detector got since it last started afresh, the newest last.
    heard: VecDeque<Frame>,
    pending: Option<Pending>,
    /// Oldest first.
    clips: VecDeque<Clip>,
}

impl Inner {
    fn view(&self) -> View {
        View {
            switch: self.switch,
            clips: self.clips.iter().map(|c| c.info.clone()).collect(),
        }
    }

    fn forget_unkept(&mut self) {
        self.heard.clear();
        self.pending = None;
    }

    /// Keep the pending clip once it is complete and its request started.
    /// True when it did.
    fn settle(&mut self, now: Instant) -> bool {
        let Some(pending) = self.pending.take_if(|p| p.confirmed && p.complete()) else {
            return false;
        };
        if self.clips.len() == MAX_CLIPS {
            self.clips.pop_front();
        }
        self.clips.push_back(pending.clip(now));
        true
    }
}

pub struct KeptWakes {
    /// `switch` is `On`: read per frame without the lock.
    holding: AtomicBool,
    /// The microphones are in use for a call or an enrollment.
    in_use: AtomicBool,
    /// Whether the clock can be trusted, so that an end can be told.
    clock_synced: fn() -> bool,
    inner: Mutex<Inner>,
    view: watch::Sender<View>,
}

impl Default for KeptWakes {
    fn default() -> Self {
        Self::new(crate::clock::synced)
    }
}

impl KeptWakes {
    pub fn new(clock_synced: fn() -> bool) -> Self {
        Self {
            holding: AtomicBool::new(false),
            in_use: AtomicBool::new(false),
            clock_synced,
            inner: Mutex::default(),
            view: watch::channel(View::default()).0,
        }
    }

    /// Frames are wanted. False while off and while waiting for the clock.
    pub fn holding(&self) -> bool {
        self.holding.load(Ordering::Relaxed)
    }

    pub fn watch(&self) -> watch::Receiver<View> {
        self.view.subscribe()
    }

    pub fn view(&self) -> View {
        self.view.borrow().clone()
    }

    fn publish(&self, inner: &Inner) {
        self.holding
            .store(matches!(inner.switch, Switch::On { .. }), Ordering::Relaxed);
        self.view.send_replace(inner.view());
    }

    // --- the switch -----------------------------------------------------------

    /// Whether [`Self::start`] can tell when the 7 days end.
    pub fn clock_synced(&self) -> bool {
        (self.clock_synced)()
    }

    /// Turn it on for [`KEEP`], or give it a new [`KEEP`]; what was kept
    /// stays. Only with a clock that can be trusted: the end outlives a
    /// restart.
    pub fn start(&self, now: Instant, wall: SystemTime) {
        let mut inner = self.inner.lock().unwrap();
        inner.switch = Switch::On {
            until: now + KEEP,
            until_unix: unix_s(wall) + KEEP.as_secs(),
        };
        self.publish(&inner);
    }

    /// It was on before a restart, until `until` (Unix seconds).
    pub fn restore(&self, until: u64) {
        let mut inner = self.inner.lock().unwrap();
        inner.switch = Switch::Waiting(until);
        self.publish(&inner);
    }

    /// Turn it off and forget everything. Returns whether it was on.
    pub fn stop(&self) -> bool {
        let mut inner = self.inner.lock().unwrap();
        let was_on = inner.switch != Switch::Off;
        if was_on {
            *inner = Inner::default();
            self.publish(&inner);
        }
        was_on
    }

    /// End it at its time, age the clips, and after a restart start again
    /// once the clock can be trusted.
    pub fn tick(&self, now: Instant, wall: SystemTime) {
        let mut inner = self.inner.lock().unwrap();
        match inner.switch {
            Switch::Off => {}
            Switch::Waiting(until) => {
                if !self.clock_synced() {
                    return;
                }
                let wall = unix_s(wall);
                let left = Duration::from_secs(until.saturating_sub(wall)).min(KEEP);
                if left.is_zero() {
                    tracing::info!("wake audio: the 7 days ended while the satellite was off");
                    inner.switch = Switch::Off;
                } else {
                    inner.switch = Switch::On {
                        until: now + left,
                        until_unix: wall + left.as_secs(),
                    };
                }
                self.publish(&inner);
            }
            Switch::On { until, .. } if now >= until => {
                tracing::info!("wake audio: the 7 days are over; what was kept is deleted");
                *inner = Inner::default();
                self.publish(&inner);
            }
            Switch::On { .. } => {
                let old = |c: &Clip| now.saturating_duration_since(c.done) >= KEEP;
                let before = inner.clips.len();
                while inner.clips.front().is_some_and(old) {
                    inner.clips.pop_front();
                }
                if inner.clips.len() != before {
                    self.publish(&inner);
                }
            }
        }
    }

    // --- the microphones --------------------------------------------------------

    /// One 20 ms frame, after the gain. `detecting`: the detector gets it
    /// too. `reset`: the detector starts afresh before it.
    pub fn frame(&self, frame: &Frame, detecting: bool, reset: bool, now: Instant) {
        let mut inner = self.inner.lock().unwrap();
        if !matches!(inner.switch, Switch::On { .. }) {
            return;
        }
        if self.in_use.load(Ordering::Relaxed) {
            inner.forget_unkept();
            return;
        }
        if let Some(pending) = &mut inner.pending {
            pending.since += 1;
            if !pending.complete() {
                pending.frames.push(*frame);
            }
            if !pending.confirmed && pending.since >= DECIDE_FRAMES {
                inner.pending = None;
            } else if inner.settle(now) {
                self.publish(&inner);
            }
        }
        if reset {
            inner.heard.clear();
        }
        if detecting {
            if inner.heard.len() == BEFORE_FRAMES {
                inner.heard.pop_front();
            }
            inner.heard.push_back(*frame);
        }
    }

    /// The detector decided on the frame that came last.
    pub fn detected(&self, id: &str, phrase: &str, score: f32, wall: SystemTime) {
        let mut inner = self.inner.lock().unwrap();
        if !matches!(inner.switch, Switch::On { .. }) {
            return;
        }
        // Whole blocks only, so that a replay cuts the audio where the
        // detector did, also when keeping began in the middle of one.
        let skip = inner.heard.len() % FRAMES_PER_BLOCK;
        let mut frames = Vec::with_capacity(BEFORE_FRAMES + AFTER_FRAMES);
        frames.extend(inner.heard.iter().skip(skip));
        inner.pending = Some(Pending {
            info: Info {
                unix_ms: wall
                    .duration_since(UNIX_EPOCH)
                    .map_or(0, |d| d.as_millis() as u64),
                id: id.to_owned(),
                phrase: phrase.to_owned(),
                score,
            },
            before: frames.len(),
            frames,
            since: 0,
            confirmed: false,
        });
    }

    /// The microphones are muted, or the capture restarted, so what follows
    /// isn't what came next: nothing that isn't kept yet survives that.
    pub fn interrupted(&self) {
        self.inner.lock().unwrap().forget_unkept();
    }

    /// A call or an enrollment uses the microphones. Nothing of it is held,
    /// so a wake right after it can't bring its end along.
    pub fn set_in_use(&self, in_use: bool) {
        self.in_use.store(in_use, Ordering::Relaxed);
    }

    // --- the Brain and the API --------------------------------------------------

    /// The wake with this word and score started a request here.
    pub fn confirm(&self, id: &str, score: f32, now: Instant) {
        let mut inner = self.inner.lock().unwrap();
        let Some(pending) = inner
            .pending
            .as_mut()
            .filter(|p| p.info.id == id && p.info.score == score)
        else {
            return;
        };
        pending.confirmed = true;
        if inner.settle(now) {
            self.publish(&inner);
        }
    }

    /// The clips that were complete at `pressed`, oldest first: a press lets
    /// go what was kept then, not what came after it.
    pub fn clips_at(&self, pressed: Instant) -> Vec<Clip> {
        let inner = self.inner.lock().unwrap();
        let kept = inner.clips.iter().filter(|c| c.done <= pressed);
        kept.cloned().collect()
    }
}

#[cfg(test)]
impl KeptWakes {
    /// Keep one wake, as the capture and the Brain do.
    pub fn keep_for_test(&self, id: &str, phrase: &str, score: f32) {
        let feed = |count| {
            for _ in 0..count {
                self.frame(&[1; FRAME_SAMPLES], true, false, Instant::now());
            }
        };
        feed(BEFORE_FRAMES);
        self.detected(id, phrase, score, SystemTime::now());
        self.confirm(id, score, Instant::now());
        feed(AFTER_FRAMES);
    }
}

fn unix_s(wall: SystemTime) -> u64 {
    wall.duration_since(UNIX_EPOCH).map_or(0, |d| d.as_secs())
}

#[cfg(test)]
mod tests {
    use super::*;

    const WORD: &str = "custom_hey_alisa";
    const FRAME: Duration = Duration::from_millis(20);

    /// Feeds numbered frames, so a clip tells which ones it holds.
    struct Rig {
        kept: KeptWakes,
        now: Instant,
        next: i16,
    }

    impl Rig {
        fn new() -> Self {
            Self {
                kept: KeptWakes::new(|| true),
                now: Instant::now(),
                next: 0,
            }
        }

        fn on() -> Self {
            let rig = Self::new();
            rig.kept.start(rig.now, SystemTime::now());
            rig
        }

        fn feed(&mut self, count: usize, detecting: bool) {
            for _ in 0..count {
                self.now += FRAME;
                self.kept
                    .frame(&[self.next; FRAME_SAMPLES], detecting, false, self.now);
                self.next += 1;
            }
        }

        fn reset(&mut self) {
            self.now += FRAME;
            self.kept
                .frame(&[self.next; FRAME_SAMPLES], true, true, self.now);
            self.next += 1;
        }

        fn detect(&self, score: f32) {
            self.kept
                .detected(WORD, "Hey Alisa", score, SystemTime::now());
        }

        /// A wake that starts a request: the frames after it go elsewhere.
        fn wake(&mut self, score: f32) {
            self.feed(BEFORE_FRAMES, true);
            self.detect(score);
            self.kept.confirm(WORD, score, self.now);
            self.feed(AFTER_FRAMES, false);
        }

        fn clips(&self) -> Vec<Clip> {
            self.kept.clips_at(self.now)
        }
    }

    /// The number of each frame in a clip.
    fn frames(clip: &Clip) -> Vec<i16> {
        clip.pcm
            .chunks_exact(FRAME_SAMPLES * 2)
            .map(|f| i16::from_le_bytes([f[0], f[1]]))
            .collect()
    }

    #[test]
    fn a_wake_that_starts_a_request_keeps_3_s_before_and_1_s_after() {
        let mut rig = Rig::on();
        rig.feed(200, true);
        rig.detect(0.9);
        rig.kept.confirm(WORD, 0.9, rig.now);
        rig.feed(AFTER_FRAMES - 1, false);
        assert!(rig.clips().is_empty(), "its last second isn't complete");
        rig.feed(100, false);

        let clips = rig.clips();
        assert_eq!(clips.len(), 1);
        // Frame 199 is the one the detector decided on.
        assert_eq!(frames(&clips[0]), (48..250).collect::<Vec<_>>());
        assert_eq!(clips[0].decision_sample, 48_640);
        assert_eq!(clips[0].pcm.len(), 129_280);
        assert_eq!(rig.kept.view().clips, [clips[0].info.clone()]);
        assert_eq!(clips[0].info.phrase, "Hey Alisa");
    }

    #[test]
    fn a_request_that_starts_after_the_last_second_still_keeps_the_clip() {
        let mut rig = Rig::on();
        rig.feed(BEFORE_FRAMES, true);
        rig.detect(0.9);
        rig.feed(AFTER_FRAMES + 10, true);
        assert!(rig.clips().is_empty());
        rig.kept.confirm(WORD, 0.9, rig.now);
        let clips = rig.clips();
        assert_eq!(clips.len(), 1);
        assert_eq!(frames(&clips[0]).len(), BEFORE_FRAMES + AFTER_FRAMES);
    }

    #[test]
    fn a_wake_that_starts_no_request_keeps_nothing() {
        let mut rig = Rig::on();
        rig.feed(BEFORE_FRAMES, true);
        rig.detect(0.9);
        // Another wake's request doesn't count for this one.
        rig.kept.confirm(WORD, 0.8, rig.now);
        rig.kept.confirm("alexa_v0.1", 0.9, rig.now);
        rig.feed(DECIDE_FRAMES, true);
        assert!(rig.clips().is_empty());
        // Too late: the audio is gone.
        rig.kept.confirm(WORD, 0.9, rig.now);
        rig.feed(AFTER_FRAMES, true);
        assert!(rig.clips().is_empty());
    }

    #[test]
    fn a_clip_does_not_reach_back_past_the_detectors_last_start() {
        let mut rig = Rig::on();
        rig.feed(200, true);
        rig.feed(30, false);
        rig.reset();
        rig.feed(39, true);
        rig.detect(0.9);
        rig.kept.confirm(WORD, 0.9, rig.now);
        rig.feed(AFTER_FRAMES, false);
        let clip = &rig.clips()[0];
        assert_eq!(clip.decision_sample, 40 * FRAME_SAMPLES as u32);
        assert_eq!(frames(clip), (230..320).collect::<Vec<_>>());
    }

    #[test]
    fn a_clip_starts_at_a_block_of_the_detector() {
        let mut rig = Rig::on();
        // Keeping began in the middle of a block: 2 frames of the first one.
        rig.feed(2 + 4 * 5, true);
        rig.detect(0.9);
        rig.kept.confirm(WORD, 0.9, rig.now);
        rig.feed(AFTER_FRAMES, false);
        assert_eq!(frames(&rig.clips()[0])[0], 2);
    }

    #[test]
    fn muting_drops_what_is_not_kept_yet_and_leaves_the_clips() {
        let mut rig = Rig::on();
        rig.wake(0.9);
        rig.feed(BEFORE_FRAMES, true);
        rig.detect(0.8);
        rig.kept.confirm(WORD, 0.8, rig.now);
        rig.feed(10, false);
        rig.kept.interrupted();
        rig.feed(AFTER_FRAMES, true);
        assert_eq!(rig.clips().len(), 1);
        // The next clip starts after the mute.
        let after = rig.next - AFTER_FRAMES as i16;
        rig.detect(0.7);
        rig.kept.confirm(WORD, 0.7, rig.now);
        rig.feed(AFTER_FRAMES, false);
        let clips = rig.clips();
        assert_eq!(clips.len(), 2);
        assert!(frames(&clips[1])[0] >= after);
    }

    /// Its last second would jump over the gap.
    #[test]
    fn a_capture_that_restarts_drops_the_clip_under_way() {
        let mut rig = Rig::on();
        rig.feed(BEFORE_FRAMES, true);
        rig.detect(0.9);
        rig.kept.confirm(WORD, 0.9, rig.now);
        rig.feed(10, false);
        rig.kept.interrupted();
        rig.feed(AFTER_FRAMES, false);
        assert!(rig.clips().is_empty());
    }

    #[test]
    fn a_clip_holds_nothing_of_a_call_or_an_enrollment_before_it() {
        let mut rig = Rig::on();
        rig.kept.set_in_use(true);
        rig.feed(BEFORE_FRAMES, true);
        rig.kept.set_in_use(false);
        rig.feed(40, true);
        rig.detect(0.9);
        rig.kept.confirm(WORD, 0.9, rig.now);
        rig.feed(AFTER_FRAMES, false);
        assert_eq!(frames(&rig.clips()[0]), (152..242).collect::<Vec<_>>());
    }

    #[test]
    fn the_oldest_clip_goes_first_and_all_fit_in_one_message() {
        let mut rig = Rig::on();
        for i in 0..=MAX_CLIPS {
            rig.next = 0;
            rig.wake(i as f32 / 100.0);
        }
        let clips = rig.clips();
        assert_eq!(clips.len(), MAX_CLIPS);
        assert_eq!(clips[0].info.score, 0.01);
        assert_eq!(clips[MAX_CLIPS - 1].info.score, 0.2);
        let bytes: usize = clips.iter().map(|c| c.pcm.len()).sum();
        assert!(bytes < 4 * 1024 * 1024 - 64 * 1024, "{bytes}");
    }

    #[test]
    fn a_press_lets_go_only_what_was_kept_then() {
        let mut rig = Rig::on();
        rig.wake(0.9);
        let pressed = rig.now;
        rig.wake(0.8);
        let clips = rig.kept.clips_at(pressed);
        assert_eq!(clips.len(), 1);
        assert_eq!(clips[0].info.score, 0.9);
    }

    #[test]
    fn nothing_is_held_while_it_is_off() {
        let mut rig = Rig::new();
        assert!(!rig.kept.holding());
        rig.wake(0.9);
        assert!(rig.clips().is_empty());
        rig.kept.start(rig.now, SystemTime::now());
        assert!(rig.kept.holding());
        rig.wake(0.9);
        assert!(rig.kept.stop());
        assert!(!rig.kept.holding());
        assert!(rig.clips().is_empty());
        assert_eq!(rig.kept.view(), View::default());
        assert!(!rig.kept.stop());
        // Turned on again, the next clip holds nothing from before.
        rig.kept.start(rig.now, SystemTime::now());
        rig.detect(0.9);
        rig.kept.confirm(WORD, 0.9, rig.now);
        rig.feed(AFTER_FRAMES, false);
        assert_eq!(rig.clips()[0].decision_sample, 0);
    }

    #[test]
    fn after_7_days_it_is_off_and_empty() {
        let mut rig = Rig::on();
        rig.wake(0.9);
        let end = rig.now + KEEP;
        rig.kept
            .tick(end - Duration::from_secs(60), SystemTime::now());
        assert_eq!(rig.kept.view().clips.len(), 1);
        rig.kept.tick(end, SystemTime::now());
        assert_eq!(rig.kept.view(), View::default());
        assert!(!rig.kept.holding());
    }

    #[test]
    fn a_clip_gets_no_older_than_7_days_when_the_time_is_extended() {
        let mut rig = Rig::on();
        rig.wake(0.9);
        let old = rig.now;
        rig.now += Duration::from_secs(6 * 24 * 3600);
        rig.kept.start(rig.now, SystemTime::now());
        assert_eq!(rig.clips().len(), 1, "extending keeps the clips");
        rig.next = 0;
        rig.wake(0.8);
        rig.kept.tick(old + KEEP, SystemTime::now());
        let view = rig.kept.view();
        assert!(view.on());
        assert_eq!(view.clips.len(), 1);
        assert_eq!(view.clips[0].score, 0.8);
    }

    #[test]
    fn after_a_restart_it_waits_for_the_clock_and_goes_on() {
        static SYNCED: AtomicBool = AtomicBool::new(false);
        let mut rig = Rig::new();
        rig.kept = KeptWakes::new(|| SYNCED.load(Ordering::Relaxed));
        let wall = SystemTime::now();
        rig.kept.restore(unix_s(wall) + 3600);
        rig.kept.tick(rig.now, wall);
        assert!(rig.kept.view().on());
        assert!(!rig.kept.holding(), "the clock can't be trusted yet");
        rig.wake(0.9);
        assert!(rig.clips().is_empty());

        SYNCED.store(true, Ordering::Relaxed);
        rig.kept.tick(rig.now, wall);
        assert_eq!(
            rig.kept.view().switch,
            Switch::On {
                until: rig.now + Duration::from_secs(3600),
                until_unix: unix_s(wall) + 3600,
            }
        );
        rig.next = 0;
        rig.wake(0.9);
        assert_eq!(rig.clips().len(), 1);
    }

    #[test]
    fn after_a_restart_an_end_in_the_past_is_off_and_one_too_far_is_7_days() {
        let rig = Rig::new();
        let wall = SystemTime::now();
        rig.kept.restore(unix_s(wall) - 1);
        rig.kept.tick(rig.now, wall);
        assert!(!rig.kept.view().on());

        rig.kept.restore(u64::MAX);
        rig.kept.tick(rig.now, wall);
        assert_eq!(
            rig.kept.view().switch,
            Switch::On {
                until: rig.now + KEEP,
                until_unix: unix_s(wall) + KEEP.as_secs(),
            }
        );
    }
}
