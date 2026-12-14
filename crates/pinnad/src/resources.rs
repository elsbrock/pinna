//! A cached sample of the satellite's CPU, load, memory and `/var` user data
//! for `Status.resources` (ADR 0020). A single-flight async mutex makes
//! concurrent status reads share one `/proc` and `statvfs` read. A new sample
//! is read at most every 5 s normally; if a read fails, the last sample is
//! returned for at most 30 s.
//! That keeps `pinna-bt`'s 500 ms `GetStatus` from reading the same counters
//! again.

use std::path::PathBuf;
use std::sync::Arc;
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

use pinna_api::Resources;
use procfs::FromRead;
use tokio::sync::Mutex;

use crate::metrics::{FsUsage, statvfs};

/// A new sample is read at most once per this interval.
const MIN_INTERVAL: Duration = Duration::from_secs(5);
/// The one-time window that gives the first sample a CPU value.
const FIRST_WINDOW: Duration = Duration::from_millis(200);
/// When a read or its task fails, the last sample may be served for this long.
const MAX_CACHED_AGE: Duration = Duration::from_secs(30);

/// The `/proc` files the sampler reads. Tests use a fixture instead.
pub(crate) trait Reader: Send + Sync + 'static {
    fn stat(&self) -> Option<String>;
    fn meminfo(&self) -> Option<String>;
    fn loadavg(&self) -> Option<String>;
    fn userdata(&self) -> Option<FsUsage>;
}

struct Proc {
    root: PathBuf,
}

impl Reader for Proc {
    fn stat(&self) -> Option<String> {
        std::fs::read_to_string(self.root.join("stat")).ok()
    }

    fn meminfo(&self) -> Option<String> {
        std::fs::read_to_string(self.root.join("meminfo")).ok()
    }

    fn loadavg(&self) -> Option<String> {
        std::fs::read_to_string(self.root.join("loadavg")).ok()
    }

    fn userdata(&self) -> Option<FsUsage> {
        statvfs("/var")
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
struct CpuTimes {
    total: u64,
    /// Idle plus iowait: time the CPUs did not do work.
    idle: u64,
    modes: [u64; 8],
}

struct Cached {
    stats: Resources,
    at: Instant,
}

#[derive(Default)]
struct State {
    last: Option<Cached>,
    prev: Option<CpuTimes>,
}

/// Reads the satellite into a [`Resources`], at most once per [`MIN_INTERVAL`].
pub struct Sampler {
    reader: Arc<dyn Reader>,
    min_interval: Duration,
    first_window: Duration,
    /// Held across the blocking read: concurrent callers wait and then use the
    /// cache instead of sampling the same counters.
    state: Mutex<State>,
    /// Tests move this clock to check the cache bounds without sleeping.
    #[cfg(test)]
    clock: Option<Arc<dyn Fn() -> Instant + Send + Sync>>,
}

impl Sampler {
    /// Read the satellite's own `/proc`.
    pub fn new() -> Self {
        Self::from_proc("/proc")
    }

    /// Read `/proc` under `root` (the development VM's guest, or tests).
    pub fn from_proc(root: impl Into<PathBuf>) -> Self {
        Self {
            reader: Arc::new(Proc { root: root.into() }),
            min_interval: MIN_INTERVAL,
            first_window: FIRST_WINDOW,
            state: Mutex::new(State::default()),
            #[cfg(test)]
            clock: None,
        }
    }

    #[cfg(test)]
    pub(crate) fn with_reader(reader: Arc<dyn Reader>) -> Self {
        Self {
            reader,
            min_interval: MIN_INTERVAL,
            first_window: Duration::ZERO,
            state: Mutex::new(State::default()),
            #[cfg(test)]
            clock: None,
        }
    }

    #[cfg(test)]
    pub(crate) fn with_timing(mut self, min_interval: Duration, first_window: Duration) -> Self {
        self.min_interval = min_interval;
        self.first_window = first_window;
        self
    }

    #[cfg(test)]
    pub(crate) fn with_clock(mut self, clock: Arc<dyn Fn() -> Instant + Send + Sync>) -> Self {
        self.clock = Some(clock);
        self
    }

    fn now(&self) -> Instant {
        #[cfg(test)]
        if let Some(clock) = &self.clock {
            return clock();
        }
        Instant::now()
    }

    /// The latest sample: a fresh one, or the last one for up to
    /// [`MAX_CACHED_AGE`] when a read fails; `None` when no source could be read.
    pub async fn sample(&self) -> Option<Resources> {
        let mut state = self.state.lock().await;
        let now = self.now();
        if let Some(cached) = &state.last
            && now.saturating_duration_since(cached.at) < self.min_interval
        {
            return Some(cached.stats.clone());
        }
        let reader = self.reader.clone();
        let prev = state.prev;
        let first_window = self.first_window;
        match tokio::task::spawn_blocking(move || read_sample(&*reader, prev, first_window)).await {
            Ok(reading) => {
                if let Some(stats) = reading.stats {
                    state.prev = reading.prev;
                    state.last = Some(Cached {
                        stats: stats.clone(),
                        at: self.now(),
                    });
                    Some(stats)
                } else {
                    cached(&state, self.now())
                }
            }
            Err(_) => {
                tracing::debug!("the resources sample task did not finish");
                cached(&state, self.now())
            }
        }
    }
}

impl Default for Sampler {
    fn default() -> Self {
        Self::new()
    }
}

fn cached(state: &State, now: Instant) -> Option<Resources> {
    state
        .last
        .as_ref()
        .filter(|c| now.saturating_duration_since(c.at) <= MAX_CACHED_AGE)
        .map(|c| c.stats.clone())
}

struct Reading {
    stats: Option<Resources>,
    prev: Option<CpuTimes>,
}

/// Blocking part of [`Sampler::sample`]. Reads memory and load after the timed
/// window, so the fields describe one moment as closely as `/proc` allows.
fn read_sample(reader: &dyn Reader, prev: Option<CpuTimes>, first_window: Duration) -> Reading {
    let stat_a = reader.stat().and_then(|text| parse_cpu(&text));
    let (base, next) = if prev.is_none() {
        if !first_window.is_zero() {
            std::thread::sleep(first_window);
        }
        (stat_a, reader.stat().and_then(|text| parse_cpu(&text)))
    } else {
        (prev, stat_a)
    };
    // Keep the last readable counters as the next baseline; a rollback or an
    // identical pair leaves CPU unset rather than dividing by zero.
    let prev = next.or(base);
    let cpu = match (base, next) {
        (Some(a), Some(b)) => cpu_percent(a, b),
        _ => None,
    };
    let mem = reader
        .meminfo()
        .and_then(|text| procfs::Meminfo::from_read(text.as_bytes()).ok());
    let load = reader
        .loadavg()
        .and_then(|text| procfs::LoadAverage::from_read(text.as_bytes()).ok())
        .map(|l| l.one);
    let userdata = reader.userdata();
    let any = cpu.is_some() || mem.is_some() || load.is_some() || userdata.is_some();
    let stats = any.then(|| Resources {
        cpu_percent: cpu,
        load1: load,
        memory_total_bytes: mem.as_ref().map(|m| m.mem_total),
        memory_available_bytes: mem.as_ref().and_then(|m| m.mem_available),
        userdata_total_bytes: userdata.as_ref().map(|u| u.total),
        userdata_available_bytes: userdata.as_ref().map(|u| u.available),
        userdata_used_bytes: userdata.as_ref().map(|u| u.used),
        sampled_unix_ms: unix_ms(),
        ..Default::default()
    });
    Reading { stats, prev }
}

/// The aggregate `cpu` line only; guest and guest_nice are already in user and
/// nice, so the first eight modes are the whole of it.
fn parse_cpu(text: &str) -> Option<CpuTimes> {
    let line = text.lines().find(|line| {
        let mut fields = line.split_whitespace();
        fields.next() == Some("cpu")
    })?;
    let mut modes = [0u64; 8];
    for (mode, value) in modes.iter_mut().zip(line.split_whitespace().skip(1)) {
        *mode = value.parse().ok()?;
    }
    Some(CpuTimes {
        total: modes.iter().sum(),
        idle: modes[3].saturating_add(modes[4]),
        modes,
    })
}

fn cpu_percent(prev: CpuTimes, next: CpuTimes) -> Option<u32> {
    if next
        .modes
        .iter()
        .zip(prev.modes.iter())
        .any(|(after, before)| after < before)
    {
        return None;
    }
    let total = next.total.checked_sub(prev.total)?;
    if total == 0 {
        return None;
    }
    let idle = next.idle.saturating_sub(prev.idle);
    let busy = total.saturating_sub(idle);
    Some(
        (100.0 * busy as f64 / total as f64)
            .round()
            .clamp(0.0, 100.0) as u32,
    )
}

fn unix_ms() -> u64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_millis() as u64)
        .unwrap_or(0)
}

#[cfg(test)]
pub(crate) mod testing {
    use super::{FsUsage, Reader};
    use std::collections::VecDeque;
    use std::sync::Mutex;
    use std::sync::atomic::{AtomicBool, AtomicUsize, Ordering};

    pub(crate) struct Fixture {
        stats: Mutex<VecDeque<Option<String>>>,
        meminfo: Mutex<Option<String>>,
        loadavg: Mutex<Option<String>>,
        userdata: Mutex<Option<FsUsage>>,
        pub stat_reads: AtomicUsize,
        pub panic_stat: AtomicBool,
    }

    impl Fixture {
        pub(crate) fn empty() -> Self {
            Self {
                stats: Mutex::new(VecDeque::new()),
                meminfo: Mutex::new(None),
                loadavg: Mutex::new(None),
                userdata: Mutex::new(None),
                stat_reads: AtomicUsize::new(0),
                panic_stat: AtomicBool::new(false),
            }
        }

        pub(crate) fn stats(self, list: &[Option<&str>]) -> Self {
            *self.stats.lock().unwrap() = list.iter().map(|s| s.map(str::to_owned)).collect();
            self
        }

        pub(crate) fn meminfo(self, text: &str) -> Self {
            *self.meminfo.lock().unwrap() = Some(text.to_owned());
            self
        }

        pub(crate) fn loadavg(self, text: &str) -> Self {
            *self.loadavg.lock().unwrap() = Some(text.to_owned());
            self
        }

        pub(crate) fn userdata(self, usage: FsUsage) -> Self {
            *self.userdata.lock().unwrap() = Some(usage);
            self
        }

        pub(crate) fn clear(&self) {
            self.stats.lock().unwrap().clear();
            *self.meminfo.lock().unwrap() = None;
            *self.loadavg.lock().unwrap() = None;
            *self.userdata.lock().unwrap() = None;
        }
    }

    impl Reader for Fixture {
        fn stat(&self) -> Option<String> {
            self.stat_reads.fetch_add(1, Ordering::SeqCst);
            assert!(
                !self.panic_stat.load(Ordering::SeqCst),
                "the test asked the stat read to fail"
            );
            let mut stats = self.stats.lock().unwrap();
            if stats.len() > 1 {
                stats.pop_front().unwrap()
            } else {
                stats.front().cloned().flatten()
            }
        }

        fn meminfo(&self) -> Option<String> {
            self.meminfo.lock().unwrap().clone()
        }

        fn loadavg(&self) -> Option<String> {
            self.loadavg.lock().unwrap().clone()
        }

        fn userdata(&self) -> Option<FsUsage> {
            *self.userdata.lock().unwrap()
        }
    }
}

#[cfg(test)]
mod tests {
    use super::testing::Fixture;
    use super::*;
    use std::sync::atomic::Ordering;

    const STAT_A: &str = "cpu  100 0 100 800 0 0 0 0 0 0\ncpu0 50 0 50 400 0 0 0 0 0 0\n";
    const STAT_B: &str = "cpu  200 0 250 1550 0 0 0 0 0 0\ncpu0 100 0 125 775 0 0 0 0 0 0\n";
    const MEMINFO: &str = "\
MemTotal:         479624 kB
MemFree:           52000 kB
MemAvailable:     347000 kB
Buffers:            8000 kB
Cached:           160000 kB
SwapCached:            0 kB
Active:           120000 kB
Inactive:         150000 kB
SwapTotal:             0 kB
SwapFree:              0 kB
Dirty:                 4 kB
Writeback:             0 kB
Mapped:            60000 kB
Slab:              20000 kB
Committed_AS:     300000 kB
VmallocTotal:     245760 kB
VmallocUsed:        5000 kB
VmallocChunk:          0 kB
";
    const LOADAVG: &str = "1.20 0.80 0.50 2/100 1234\n";
    const USERDATA: FsUsage = FsUsage {
        total: 187_854_848,
        used: 132_718_592,
        available: 44_941_312,
        reserved: 10_194_944,
    };

    fn sampler(fixture: &Arc<Fixture>) -> Sampler {
        Sampler::with_reader(fixture.clone())
    }

    fn sequence() -> Arc<Fixture> {
        Arc::new(
            Fixture::empty()
                .stats(&[Some(STAT_A), Some(STAT_B)])
                .meminfo(MEMINFO)
                .loadavg(LOADAVG)
                .userdata(USERDATA),
        )
    }

    fn test_clock(
        start: Instant,
    ) -> (
        Arc<std::sync::Mutex<Instant>>,
        Arc<dyn Fn() -> Instant + Send + Sync>,
    ) {
        let cell = Arc::new(std::sync::Mutex::new(start));
        let read = cell.clone();
        (cell, Arc::new(move || *read.lock().unwrap()))
    }

    #[tokio::test]
    async fn the_first_sample_has_cpu_memory_and_load() {
        let fixture = sequence();
        let sample = sampler(&fixture).sample().await.unwrap();
        assert_eq!(sample.cpu_percent, Some(25));
        assert_eq!(sample.load1, Some(1.20));
        assert_eq!(sample.memory_total_bytes, Some(491_134_976));
        assert_eq!(sample.memory_available_bytes, Some(355_328_000));
        assert_eq!(sample.userdata_total_bytes, Some(187_854_848));
        assert_eq!(sample.userdata_available_bytes, Some(44_941_312));
        assert_eq!(sample.userdata_used_bytes, Some(132_718_592));
        assert!(sample.sampled_unix_ms > 0);
    }

    /// Waiting for storage is not busy; it is idle like idle itself.
    #[tokio::test]
    async fn iowait_is_not_busy() {
        let fixture = Arc::new(
            Fixture::empty()
                .stats(&[
                    Some("cpu  100 0 100 800 100 0 0 0 0 0\n"),
                    Some("cpu  200 0 250 1500 150 0 0 0 0 0\n"),
                ])
                .meminfo(MEMINFO),
        );
        let sample = sampler(&fixture).sample().await.unwrap();
        assert_eq!(sample.cpu_percent, Some(25));
    }

    #[tokio::test]
    async fn a_zero_window_with_identical_counters_leaves_cpu_unset() {
        let fixture = Arc::new(
            Fixture::empty()
                .stats(&[Some(STAT_A), Some(STAT_A)])
                .meminfo(MEMINFO)
                .loadavg(LOADAVG),
        );
        let sample = sampler(&fixture).sample().await.unwrap();
        assert_eq!(sample.cpu_percent, None);
        assert!(sample.memory_total_bytes.is_some());
        assert_eq!(sample.load1, Some(1.20));
    }

    #[tokio::test]
    async fn a_second_read_that_fails_leaves_cpu_unset_but_keeps_memory() {
        let fixture = Arc::new(
            Fixture::empty()
                .stats(&[Some(STAT_A), None])
                .meminfo(MEMINFO)
                .loadavg(LOADAVG),
        );
        let sample = sampler(&fixture).sample().await.unwrap();
        assert_eq!(sample.cpu_percent, None);
        assert!(sample.memory_total_bytes.is_some());
    }

    #[tokio::test]
    async fn rolled_back_counters_reset_the_baseline_without_a_percentage() {
        let fixture = Arc::new(
            Fixture::empty()
                .stats(&[Some(STAT_A), Some(STAT_B), Some(STAT_A)])
                .meminfo(MEMINFO),
        );
        let sampler = sampler(&fixture).with_timing(Duration::ZERO, Duration::ZERO);
        assert_eq!(sampler.sample().await.unwrap().cpu_percent, Some(25));
        // A after B: every mode is lower, so the baseline resets and CPU is unset.
        let sample = sampler.sample().await.unwrap();
        assert_eq!(sample.cpu_percent, None);
        assert!(sample.memory_total_bytes.is_some());
    }

    #[tokio::test]
    async fn missing_sources_leave_fields_unset_and_all_missing_leaves_resources_absent() {
        let fixture = Arc::new(Fixture::empty().meminfo(MEMINFO));
        let sample = sampler(&fixture).sample().await.unwrap();
        assert_eq!(sample.cpu_percent, None);
        assert_eq!(sample.load1, None);
        assert!(sample.memory_total_bytes.is_some());
        assert_eq!(sample.userdata_total_bytes, None);
        assert_eq!(sample.userdata_available_bytes, None);
        assert_eq!(sample.userdata_used_bytes, None);

        let empty = Arc::new(Fixture::empty());
        assert!(sampler(&empty).sample().await.is_none());
    }

    #[tokio::test]
    async fn userdata_is_unset_when_statvfs_is_missing() {
        // CPU, memory and load read, but no /var/statvfs: the resources stay.
        let fixture = Arc::new(
            Fixture::empty()
                .stats(&[Some(STAT_A), Some(STAT_B)])
                .meminfo(MEMINFO)
                .loadavg(LOADAVG),
        );
        let sample = sampler(&fixture).sample().await.unwrap();
        assert_eq!(sample.cpu_percent, Some(25));
        assert!(sample.memory_total_bytes.is_some());
        assert_eq!(sample.load1, Some(1.20));
        assert_eq!(sample.userdata_total_bytes, None);
        assert_eq!(sample.userdata_available_bytes, None);
        assert_eq!(sample.userdata_used_bytes, None);
    }

    #[tokio::test]
    async fn only_stat_has_cpu_only_mem_has_memory_only_load_has_load() {
        let stat = Arc::new(Fixture::empty().stats(&[Some(STAT_A), Some(STAT_B)]));
        let sample = sampler(&stat).sample().await.unwrap();
        assert_eq!(sample.cpu_percent, Some(25));
        assert_eq!(sample.memory_total_bytes, None);
        assert_eq!(sample.load1, None);

        let mem = Arc::new(Fixture::empty().meminfo(MEMINFO));
        let sample = sampler(&mem).sample().await.unwrap();
        assert_eq!(sample.cpu_percent, None);
        assert!(sample.memory_total_bytes.is_some());
        assert_eq!(sample.load1, None);

        let load = Arc::new(Fixture::empty().loadavg(LOADAVG));
        let sample = sampler(&load).sample().await.unwrap();
        assert_eq!(sample.cpu_percent, None);
        assert_eq!(sample.memory_total_bytes, None);
        assert_eq!(sample.load1, Some(1.20));

        let none = Arc::new(Fixture::empty());
        assert!(sampler(&none).sample().await.is_none());
    }

    #[tokio::test]
    async fn only_userdata_is_a_resources_sample_with_the_other_fields_unset() {
        let fixture = Arc::new(Fixture::empty().userdata(USERDATA));
        let sample = sampler(&fixture).sample().await.unwrap();
        assert_eq!(sample.cpu_percent, None);
        assert_eq!(sample.memory_total_bytes, None);
        assert_eq!(sample.load1, None);
        assert_eq!(sample.userdata_total_bytes, Some(187_854_848));
        assert_eq!(sample.userdata_available_bytes, Some(44_941_312));
        assert_eq!(sample.userdata_used_bytes, Some(132_718_592));
    }

    #[tokio::test]
    async fn a_stat_read_without_cpu_or_other_values_is_not_a_sample() {
        // One successful stat read and no second read: no CPU, no memory/load.
        let fixture = Arc::new(Fixture::empty().stats(&[Some(STAT_A), None]));
        assert!(sampler(&fixture).sample().await.is_none());
    }

    #[tokio::test]
    async fn all_current_sources_missing_returns_the_cache_not_a_timestamp_only_sample() {
        let fixture = sequence();
        let start = Instant::now();
        let (clock, read) = test_clock(start);
        let sampler = sampler(&fixture)
            .with_timing(MIN_INTERVAL, Duration::ZERO)
            .with_clock(read);
        let first = sampler.sample().await.unwrap();
        fixture.clear();
        *clock.lock().unwrap() = start + MIN_INTERVAL;
        let second = sampler.sample().await.unwrap();
        assert_eq!(second.sampled_unix_ms, first.sampled_unix_ms);
        assert_eq!(second.memory_total_bytes, first.memory_total_bytes);
        assert_eq!(second.cpu_percent, first.cpu_percent);
    }

    #[tokio::test]
    async fn the_cache_is_fresh_before_5s_and_reads_again_at_5s() {
        let fixture = sequence();
        let start = Instant::now();
        let (clock, read) = test_clock(start);
        let sampler = sampler(&fixture)
            .with_timing(MIN_INTERVAL, Duration::ZERO)
            .with_clock(read);
        sampler.sample().await.unwrap();
        assert_eq!(fixture.stat_reads.load(Ordering::SeqCst), 2);
        *clock.lock().unwrap() = start + Duration::from_millis(4_999);
        sampler.sample().await.unwrap();
        assert_eq!(fixture.stat_reads.load(Ordering::SeqCst), 2);
        *clock.lock().unwrap() = start + MIN_INTERVAL;
        sampler.sample().await.unwrap();
        assert_eq!(fixture.stat_reads.load(Ordering::SeqCst), 3);
    }

    #[tokio::test]
    async fn a_failed_read_may_repeat_the_last_sample_for_30s() {
        let fixture = sequence();
        let start = Instant::now();
        let (clock, read) = test_clock(start);
        let sampler = sampler(&fixture)
            .with_timing(MIN_INTERVAL, Duration::ZERO)
            .with_clock(read);
        let first = sampler.sample().await.unwrap();
        fixture.panic_stat.store(true, Ordering::SeqCst);

        *clock.lock().unwrap() = start + Duration::from_millis(29_999);
        let near = sampler.sample().await.unwrap();
        assert_eq!(near.sampled_unix_ms, first.sampled_unix_ms);

        *clock.lock().unwrap() = start + MAX_CACHED_AGE;
        let at = sampler.sample().await.unwrap();
        assert_eq!(at.sampled_unix_ms, first.sampled_unix_ms);

        *clock.lock().unwrap() = start + MAX_CACHED_AGE + Duration::from_millis(1);
        assert!(sampler.sample().await.is_none());
    }

    #[tokio::test]
    async fn a_second_sample_within_the_interval_comes_from_the_cache() {
        let fixture = sequence();
        let sampler = sampler(&fixture);
        let first = sampler.sample().await.unwrap();
        assert_eq!(fixture.stat_reads.load(Ordering::SeqCst), 2);
        let second = sampler.sample().await.unwrap();
        assert_eq!(second.sampled_unix_ms, first.sampled_unix_ms);
        assert_eq!(fixture.stat_reads.load(Ordering::SeqCst), 2);
    }

    #[tokio::test]
    async fn a_zero_interval_samples_again() {
        let fixture = sequence();
        let sampler = sampler(&fixture).with_timing(Duration::ZERO, Duration::ZERO);
        let first = sampler.sample().await.unwrap();
        assert_eq!(fixture.stat_reads.load(Ordering::SeqCst), 2);
        sampler.sample().await.unwrap();
        assert_eq!(fixture.stat_reads.load(Ordering::SeqCst), 3);
        assert!(first.sampled_unix_ms > 0);
    }

    #[tokio::test]
    async fn concurrent_samples_share_one_read() {
        let fixture = Arc::new(
            Fixture::empty()
                .stats(&[Some(STAT_A), Some(STAT_B)])
                .meminfo(MEMINFO)
                .loadavg(LOADAVG),
        );
        let sampler = Arc::new(sampler(&fixture));
        let (a, b) = tokio::join!(sampler.sample(), sampler.sample());
        let (a, b) = (a.unwrap(), b.unwrap());
        assert_eq!(a.sampled_unix_ms, b.sampled_unix_ms);
        assert_eq!(fixture.stat_reads.load(Ordering::SeqCst), 2);
    }

    #[tokio::test]
    async fn a_cancelled_first_sample_neither_blocks_nor_seeds_the_next() {
        let fixture = sequence();
        let sampler = sampler(&fixture).with_timing(Duration::ZERO, Duration::from_millis(20));
        let cancelled = tokio::time::timeout(Duration::from_millis(1), sampler.sample()).await;
        assert!(cancelled.is_err(), "the first window was cancelled");
        // The mutex was released with the cancelled caller; the next reader starts
        // a first sample of its own and the cancelled result can't overwrite it.
        let sample = tokio::time::timeout(Duration::from_secs(1), sampler.sample())
            .await
            .expect("the cancelled caller released the mutex")
            .unwrap();
        assert!(sample.memory_total_bytes.is_some());
    }

    #[tokio::test]
    async fn a_failed_sample_task_returns_the_recent_cache() {
        let fixture = sequence();
        let sampler = sampler(&fixture).with_timing(Duration::ZERO, Duration::ZERO);
        let first = sampler.sample().await.unwrap();
        fixture.panic_stat.store(true, Ordering::SeqCst);
        let second = sampler.sample().await.unwrap();
        assert_eq!(second.sampled_unix_ms, first.sampled_unix_ms);
    }
}
