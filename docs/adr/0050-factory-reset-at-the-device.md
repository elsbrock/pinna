# ADR 0050: A factory reset at the device

Status: proposed (2026-12-13). Amends ADR 0028 (a satellite with a saved
network that is out of range is reachable over USB only) and ADR 0010 (only
the dashboard resets a satellite). Builds on ADR 0010's reset, which it runs
unchanged, and on ADR 0029 (being at the device is enough to reset the
dashboard password). Asked for in discussion #12.

## Context

- **A satellite whose saved network is gone can't be reached without USB.**
  After a move, a new router, or a new network name or password, it still has
  a saved network, so it doesn't run its setup hotspot (ADR 0028). The
  dashboard, where the factory reset is (ADR 0010), is then out of reach.
  - On the Echo Dot (2nd gen), USB is a socket.
  - On the Echo (2nd gen), it is pogo pins in the base, and on the Echo Dot
    (5th gen) it is test pads under the foot. Most owners have no cable for
    either.
  - Today's workaround is a phone that offers a hotspot with the old network's
    name and password.
- **Discussion #12 (2026-12-12):** the owner of two Echo (2nd gen) asks for a
  way at the device itself. A second owner points out that a gesture that
  only forgets the Wi-Fi, or a hotspot that opens by itself, would hand
  whoever is in the room a satellite that still holds the owner's keys, notes
  and voiceprints. Both settle on a full factory reset at the device. It
  leaves nothing to take: the reset deletes everything the owner set.
- **ADR 0010's reset:** pinnad writes `/var/lib/pinna/factory-reset` and
  restarts. Early in the next boot, `pinna-factory-reset.service` deletes
  `/var/lib/pinna` and the SSH host key, and tmpfiles seeds them again from
  the image. The journal stays. A release image carries no Wi-Fi network, so
  the satellite then runs its setup hotspot. An image built with a Wi-Fi
  network or an ESPHome key (`secrets/`) seeds them again.
  - The typed name is checked by the `FactoryReset` call, not by the reset.
  - If the restart fails, the marker stays, and the next start, whenever it
    comes, deletes everything with nobody at the device. This is a bug of
    the dashboard's reset today.
- **The buttons:** every model has Volume Up, Volume Down, Action and
  Microphone off.
  - Action has a job at press-down and owner-chosen actions for a double
    press and a 2 s hold (ADR 0048).
  - On the MT8163 Echos, Microphone off is the PMIC's power key and also
    latches the hardware mute (`pinna-board`). Whether a long hold trips the
    PMIC's own long-press reset isn't measured.
  - The volume keys change the volume at press-down and repeat after 400 ms,
    every 150 ms. Neither has a hold action.
- **The bootloader reads the volume keys at power-on.** On the MT8163 Echos,
  Kaeru opens fastboot on Volume Down and boots `recovery` on Volume Up
  (ADR 0012, ADR 0019). On the Echo Dot (5th gen), Volume Up starts slot B
  (ADR 0035). A restart while either key is still held ends up there, not
  in Pinna.
- **Being at the device already counts** (ADR 0029). A press of Action lets
  an owner who forgot the dashboard password set a new one. Someone in the
  room can also unplug the satellite or take it.

## Decision

- **Holding Volume Up and Volume Down together for 10 seconds resets the
  satellite.** The reset is ADR 0010's: the marker, the restart, and the
  same things deleted. The journal stays, so a reset that went wrong can be
  traced. pinnad calls the reset directly, without the `FactoryReset` call's
  typed name: being at the device is the confirmation. Whatever the reset
  refuses, it refuses for both (ADR 0025's development builds, once built).
- **The 10 seconds start when the second key goes down.** Until then, the
  first key works as always: its press changes the volume and reaches Home
  Assistant, and holding it repeats.
- **The reset starts when both keys are released, not at 10 seconds.** A
  restart with a volume key held would start the bootloader's fastboot or
  recovery.
  - Releasing either key before 10 seconds cancels. Nothing changes. Pressing
    the released key again while the other is still held starts a new 10
    seconds.
  - After 10 seconds, the reset waits for both keys to be up. Releasing one
    and pressing it again changes nothing.
  - If both aren't up within a minute after the ring turns white, the hold is
    cancelled. A key whose release went missing (an input device that
    reappeared) then can't hold the ring white for good.
- **The ring shows it, above everything else:**
  - While both keys are held, a white arc grows clockwise from pixel 0 and
    fills the ring at 10 seconds.
  - At 10 seconds, the whole ring turns steady white and a short tone plays:
    release now. The tone stops nothing: it plays after a reply or an
    announcement that is already playing, and music ducks under it, as under
    every chime. It plays at a floor, so a satellite at volume 0 sounds it
    too. A satellite without a speaker shows the ring only.
  - On release, the ring goes dark and the satellite restarts. The boot
    stages (ADR 0012) follow, then the setup hotspot's arc (ADR 0028).
  - On a cancel, the ring returns to what it showed.
  - The arc keeps a floor of brightness, so a ring at its lowest brightness
    still shows it.
  - White is the colour of the setup arc and the confirmation (ADR 0028,
    ADR 0029), and Home Assistant's light can be steady white too. The fill
    tells them apart: none of them fills, and the steady white follows the
    fill while the keys are held. The colour and levels are placeholders,
    settled by eye on the device.
- **While both keys are held, they don't change the volume.** The first key
  changes it by one step at press-down, as always, before the second goes
  down. The second key's press, and the repeats of both, do nothing, and the
  second press sends no event to Home Assistant. After a cancel, the key
  still held stays silent until it is released.
- **It works in every state** in which pinnad runs: with the microphones off,
  during a request, an alarm, a call or a calibration, while a confirmation
  waits, while the hotspot runs, and with a dashboard password set. A
  confirmation takes only Action (ADR 0029), so the two don't meet. A
  calibration's step from the first key stays. During an install, the reset
  restarts into the running slot: an update marks its target unbootable until
  it is written (ADR 0019).
- **Only a hold that starts while pinnad runs counts.** pinnad sees key
  transitions, not keys already held when it starts. There is no reset at
  power-on: the bootloader owns both keys then. In recovery and rescue mode,
  USB is the way back (ADR 0019). A satellite whose pinnad doesn't start ends
  up there by itself (ADR 0003).
- **If the marker can't be written,** the ring shows the Error flashes, the
  log says why, and the satellite doesn't restart.
- **If the restart fails, pinnad deletes the marker** and the restart's
  reason, and the ring shows the Error flashes. A later start then doesn't
  reset a satellite that nobody asked to reset at that time, and its report
  doesn't name a reset. This holds for the dashboard's reset too.
- **The log says what happened**, at each step: the hold started, cancelled,
  or reset the satellite. The restart's reason is `factory-reset`, as for the
  dashboard's.
- **No Home Assistant entity and no setting.** It is a gesture for when the
  dashboard and Home Assistant are out of reach. It can't be turned off: an
  owner who could turn it off could lock themselves out.
- **The detection is in `pinna-hal`'s key tracker**, which already handles
  repeats and long presses with explicit timestamps, so the timing is tested
  without hardware. The ring is a new effect in `anim.rs` and
  `design/ring.ts` together.

## Consequences

- **ADR 0028 changes:** a satellite with a saved network that is out of range
  no longer needs USB. Holding the volume keys resets it, and it then runs
  its setup hotspot. Its settings are gone and are set up again.
- **ADR 0010 changes:** anyone in the room can reset a satellite, not only
  someone on the LAN. With a dashboard password set, someone on the LAN can't
  reset it (ADR 0029), but someone in the room still can.
  - What they get is a satellite with nothing the owner set on it: no keys,
    no password, no notes, no voiceprints, no Wi-Fi networks. An image built
    with a Wi-Fi network or an ESPHome key brings those back; a release
    carries neither.
  - Until its owner joins the hotspot, anyone in range who knows the
    published hotspot password can set the satellite up, as with a new one
    (ADR 0028).
  - What the owner loses is everything the reset deletes: the settings, the
    service keys of standalone mode, the notes, reminders and alarms, and the
    voiceprints. Home Assistant shows the satellite as unavailable until it
    is added again, and a satellite group keeps listing it until it is
    removed there.
- A child playing with the buttons would have to hold two keys for 10
  seconds while the ring fills. Releasing either key stops it. Whether
  lifting an Echo (2nd gen) by its top, where the buttons are, can hold both
  keys isn't measured.
- A self-built image with a Wi-Fi network comes back with it, so the reset
  doesn't bring the hotspot when that network is gone. The docs say so.
- The docs gain the gesture where an owner without the dashboard looks: the
  troubleshooting steps for a missing hotspot, before USB, and the ring and
  buttons page. The reset on the settings page and the Wi-Fi setup in the
  install guide mention it.
- **Rejected:**
  - **Forgetting only the Wi-Fi, or opening the hotspot by itself** when no
    saved network is in range (discussion #12's first ideas): the satellite
    would keep the owner's keys, password and voiceprints for whoever is in
    the room, or joins its hotspot.
  - **Microphone off and Volume Down**, Amazon's combination for these
    models: Microphone off toggles the hardware mute at each press on the
    MT8163 Echos, and its long hold is the PMIC's power key.
  - **Action with a volume key:** Action acts at press-down and has its own
    hold (ADR 0048).
  - **A reset at power-on in `pinna-init`:** the bootloader takes both
    volume keys at power-on, and Action at start is ADR 0019's way into
    recovery.
  - **20 seconds:** two keys held for 10 seconds don't happen by accident.
  - **Deleting the journal as well:** at the default log level it holds
    device events, not what people said, and a reset that went wrong could no
    longer be traced. Both resets keep it.
