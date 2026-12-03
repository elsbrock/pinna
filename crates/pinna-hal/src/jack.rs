//! State of the Echo Dot (2nd gen)'s headphone switch (ADR 0004).

use evdev::{EventSummary, SwitchCode};
use tokio::sync::watch;

const HEADPHONE: SwitchCode = SwitchCode::SW_HEADPHONE_INSERT;

/// Read the state at startup and follow plug changes. When the kernel
/// pre-dates plug detection, the caller keeps the normal speaker route.
pub fn watch() -> Option<watch::Receiver<bool>> {
    let (_, device) = evdev::enumerate().find(|(_, device)| {
        device.name() == Some("pinna-headphone-jack")
            && device
                .supported_switches()
                .is_some_and(|s| s.contains(HEADPHONE))
    })?;
    let mut stream = device.into_event_stream().ok()?;
    let initial = stream.device().get_switch_state().ok()?;
    let (state, rx) = watch::channel(initial.contains(HEADPHONE));
    tokio::spawn(async move {
        loop {
            let event = tokio::select! {
                _ = state.closed() => return,
                event = stream.next_event() => event,
            };
            let switches = match event {
                Ok(event)
                    if matches!(event.destructure(), EventSummary::Switch(_, HEADPHONE, _)) =>
                {
                    stream.device().get_switch_state()
                }
                Ok(_) => continue,
                Err(error) => Err(error),
            };
            match switches {
                Ok(switches) => {
                    state.send_replace(switches.contains(HEADPHONE));
                }
                Err(error) => {
                    tracing::warn!(%error, "headphone jack state is unavailable");
                    break;
                }
            }
        }
    });
    Some(rx)
}
