//! State of the Echo Dot (2nd gen)'s headphone switch (ADR 0004).

use std::io;
use std::time::Duration;

use evdev::{EventStream, EventSummary, SwitchCode};
use tokio::sync::watch;

const HEADPHONE: SwitchCode = SwitchCode::SW_HEADPHONE_INSERT;
/// How long a failed read waits before the device is opened again. A driver
/// that reloads, or a device that drops out for a moment, comes back alone.
const RETRY: Duration = Duration::from_secs(5);

/// Read the state at startup and follow plug changes. When the kernel
/// pre-dates plug detection, the caller keeps the normal speaker route. A
/// read that fails later is retried every 5 s; the channel stays open meanwhile.
pub fn watch() -> Option<watch::Receiver<bool>> {
    let mut stream = open()?;
    let initial = stream.device().get_switch_state().ok()?;
    let (state, rx) = watch::channel(initial.contains(HEADPHONE));
    tokio::spawn(async move {
        while let Err(error) = follow(&mut stream, &state).await {
            tracing::warn!(%error, "headphone jack state is unavailable, retrying every 5 s");
            let Some(reopened) = reopen(&state).await else {
                return;
            };
            stream = reopened;
        }
    });
    Some(rx)
}

/// The switch's device, opened for its events, if the kernel has one.
fn open() -> Option<EventStream> {
    let (_, device) = evdev::enumerate().find(|(_, device)| {
        device.name() == Some("pinna-headphone-jack")
            && device
                .supported_switches()
                .is_some_and(|s| s.contains(HEADPHONE))
    })?;
    device.into_event_stream().ok()
}

/// Sends each change of the switch until the receiver is gone (`Ok`), or
/// until a read fails.
async fn follow(stream: &mut EventStream, state: &watch::Sender<bool>) -> io::Result<()> {
    loop {
        let event = tokio::select! {
            _ = state.closed() => return Ok(()),
            event = stream.next_event() => event?,
        };
        if matches!(event.destructure(), EventSummary::Switch(_, HEADPHONE, _)) {
            let switches = stream.device().get_switch_state()?;
            state.send_replace(switches.contains(HEADPHONE));
        }
    }
}

/// Opens the switch again every 5 s until a read works, and sends the state
/// it reads. `None` once the receiver is gone.
async fn reopen(state: &watch::Sender<bool>) -> Option<EventStream> {
    loop {
        tokio::select! {
            _ = state.closed() => return None,
            _ = tokio::time::sleep(RETRY) => {}
        }
        let Some(stream) = open() else { continue };
        if let Ok(switches) = stream.device().get_switch_state() {
            state.send_replace(switches.contains(HEADPHONE));
            return Some(stream);
        }
    }
}
