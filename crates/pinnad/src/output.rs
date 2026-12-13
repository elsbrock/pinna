//! Where the satellite's sound goes: the built-in speaker or the 3.5 mm jack
//! (AUX). The owner chooses, and a cable in the jack counts for Automatic
//! (ADR 0004).
//!
//! A plug change counts once the jack has held its new state for a second,
//! so a cable that is half in doesn't cycle the amplifier, which cracks at
//! every power-up (ADR 0004).

use std::time::Duration;

use tokio::sync::watch;
use tokio::time::Instant;

use crate::settings::AudioOutputChoice;

/// How long a plug state must hold before it counts (ADR 0004).
const SETTLE: Duration = Duration::from_secs(1);

/// The output that plays, and the cable, as the status reports them.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Status {
    /// Sound goes to the 3.5 mm jack, not the built-in speaker.
    pub aux: bool,
    /// A cable is plugged in. `None` where the jack can't be read.
    pub cable: Option<bool>,
}

/// The channels of a running route.
pub struct Output {
    /// Where the owner's choice goes on a change.
    pub choice: watch::Sender<AudioOutputChoice>,
    /// True while playback goes to AUX; the speaker follows it.
    pub aux: watch::Receiver<bool>,
    /// The output that plays and the cable.
    pub status: watch::Receiver<Status>,
}

/// Whether playback goes to AUX, for a choice and a plug state (ADR 0004).
/// Without a readable jack, Automatic plays on the built-in speaker.
pub fn route(choice: AudioOutputChoice, cable: Option<bool>) -> bool {
    match choice {
        AudioOutputChoice::Automatic => cable == Some(true),
        AudioOutputChoice::Speaker => false,
        AudioOutputChoice::Aux => true,
    }
}

/// Follows the choice and the jack in the background. `jack` is `None`
/// where the jack can't be read.
pub fn start(choice: AudioOutputChoice, jack: Option<watch::Receiver<bool>>) -> Output {
    let (choice_tx, choice_rx) = watch::channel(choice);
    let cable = jack.as_ref().map(|jack| *jack.borrow());
    let status = Status {
        aux: route(choice, cable),
        cable,
    };
    let (aux_tx, aux_rx) = watch::channel(status.aux);
    let (status_tx, status_rx) = watch::channel(status);
    tokio::spawn(follow(choice_rx, jack, cable, aux_tx, status_tx));
    Output {
        choice: choice_tx,
        aux: aux_rx,
        status: status_rx,
    }
}

/// Applies a choice at once, and a plug state once it has held for
/// [`SETTLE`]. Ends when the choice's sender is gone.
async fn follow(
    mut choice: watch::Receiver<AudioOutputChoice>,
    mut jack: Option<watch::Receiver<bool>>,
    mut cable: Option<bool>,
    aux: watch::Sender<bool>,
    status: watch::Sender<Status>,
) {
    // The plug state that differs from `cable`, and when it counts.
    let mut plugged: Option<(bool, Instant)> = None;
    let mut logged = None;
    publish(*choice.borrow(), cable, &aux, &status, &mut logged);
    loop {
        tokio::select! {
            changed = choice.changed() => {
                if changed.is_err() {
                    return;
                }
                let chosen = *choice.borrow_and_update();
                publish(chosen, cable, &aux, &status, &mut logged);
            }
            plug = async {
                match jack.as_mut() {
                    Some(rx) => rx.changed().await.ok().map(|()| *rx.borrow_and_update()),
                    None => std::future::pending().await,
                }
            } => match plug {
                // A state that goes back to `cable` is a flap: nothing counts.
                Some(now) => plugged = (Some(now) != cable).then(|| (now, Instant::now() + SETTLE)),
                // The jack's sender is gone: the last state stays.
                None => jack = None,
            },
            _ = async {
                match plugged {
                    Some((_, due)) => tokio::time::sleep_until(due).await,
                    None => std::future::pending().await,
                }
            } => {
                if let Some((now, _)) = plugged.take() {
                    cable = Some(now);
                    publish(*choice.borrow(), cable, &aux, &status, &mut logged);
                }
            }
        }
    }
}

/// Sends the output for a choice and a cable to the speaker and the status,
/// and logs it when the output that plays changes.
fn publish(
    choice: AudioOutputChoice,
    cable: Option<bool>,
    aux: &watch::Sender<bool>,
    status: &watch::Sender<Status>,
    logged: &mut Option<bool>,
) {
    let next = Status {
        aux: route(choice, cable),
        cable,
    };
    aux.send_if_modified(|a| {
        let changed = *a != next.aux;
        *a = next.aux;
        changed
    });
    status.send_if_modified(|s| {
        let changed = *s != next;
        *s = next;
        changed
    });
    if *logged != Some(next.aux) {
        *logged = Some(next.aux);
        tracing::info!("audio output: {}", line(choice, cable, next.aux));
    }
}

/// The log line for the output that plays (ADR 0004).
fn line(choice: AudioOutputChoice, cable: Option<bool>, aux: bool) -> String {
    let output = if aux { "AUX" } else { "built-in speaker" };
    let plug = match cable {
        Some(true) => "cable plugged in",
        Some(false) => "no cable plugged in",
        None => "jack can't be read",
    };
    match choice {
        AudioOutputChoice::Automatic => format!("{output} (Automatic, {plug})"),
        AudioOutputChoice::Speaker => format!("{output} (chosen)"),
        AudioOutputChoice::Aux => format!("{output} (chosen, {plug})"),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Lets the route's task run until it waits for the next change.
    async fn settle() {
        for _ in 0..10 {
            tokio::task::yield_now().await;
        }
    }

    #[test]
    fn the_route_table() {
        use AudioOutputChoice::{Automatic, Aux, Speaker};
        assert!(route(Automatic, Some(true)));
        assert!(!route(Automatic, Some(false)));
        assert!(!route(Automatic, None));
        assert!(!route(Speaker, Some(true)));
        assert!(!route(Speaker, Some(false)));
        assert!(!route(Speaker, None));
        assert!(route(Aux, Some(true)));
        assert!(route(Aux, Some(false)));
        assert!(route(Aux, None));
    }

    #[test]
    fn the_log_line_names_the_output_the_choice_and_the_cable() {
        use AudioOutputChoice::{Automatic, Aux, Speaker};
        assert_eq!(
            line(Automatic, Some(true), true),
            "AUX (Automatic, cable plugged in)"
        );
        assert_eq!(
            line(Speaker, Some(true), false),
            "built-in speaker (chosen)"
        );
        assert_eq!(
            line(Aux, Some(false), true),
            "AUX (chosen, no cable plugged in)"
        );
    }

    #[tokio::test(start_paused = true)]
    async fn a_flap_shorter_than_a_second_is_no_change() {
        let (jack, plugged) = watch::channel(false);
        let out = start(AudioOutputChoice::Automatic, Some(plugged));
        settle().await;
        jack.send_replace(true);
        settle().await;
        tokio::time::advance(Duration::from_millis(500)).await;
        jack.send_replace(false);
        settle().await;
        tokio::time::advance(Duration::from_secs(2)).await;
        settle().await;
        assert!(!*out.aux.borrow());
        assert_eq!(out.status.borrow().cable, Some(false));
    }

    #[tokio::test(start_paused = true)]
    async fn a_plug_state_held_for_a_second_counts() {
        let (jack, plugged) = watch::channel(false);
        let out = start(AudioOutputChoice::Automatic, Some(plugged));
        settle().await;
        jack.send_replace(true);
        settle().await;
        tokio::time::advance(Duration::from_millis(900)).await;
        settle().await;
        assert!(!*out.aux.borrow());
        tokio::time::advance(Duration::from_millis(200)).await;
        settle().await;
        assert!(*out.aux.borrow());
        assert_eq!(out.status.borrow().cable, Some(true));
    }

    #[tokio::test(start_paused = true)]
    async fn a_setting_change_counts_at_once() {
        let (_jack, plugged) = watch::channel(true);
        let out = start(AudioOutputChoice::Automatic, Some(plugged));
        settle().await;
        assert!(*out.aux.borrow());
        out.choice.send_replace(AudioOutputChoice::Speaker);
        settle().await;
        assert!(!*out.aux.borrow());
        assert_eq!(out.status.borrow().cable, Some(true));
        out.choice.send_replace(AudioOutputChoice::Aux);
        settle().await;
        assert!(*out.aux.borrow());
    }
}
