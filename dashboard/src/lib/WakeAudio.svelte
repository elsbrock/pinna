<!-- Keeps the audio of the last wakes on the satellite, and downloads it
     (ADR 0051). Turning it on and each download take a press of Action. The
     satellite holds the clips in memory; the ZIP file is built here. -->
<script lang="ts">
  import { onMount, tick } from "svelte";

  import { ConfirmationPurpose } from "../gen/pinna/v1/device_pb.ts";
  import Confirm from "./Confirm.svelte";
  import ConfirmAtSatellite from "./ConfirmAtSatellite.svelte";
  import { client, device, errorSentence } from "./device.svelte.ts";
  import External from "./External.svelte";
  import Group from "./Group.svelte";
  import Icon from "./Icon.svelte";
  import { security } from "./security.svelte.ts";
  import SwitchRow from "./SwitchRow.svelte";
  import { toasts } from "./toast.svelte.ts";
  import { DOCS, when } from "./view.ts";
  import { clipsZip, endsAt, keepHint, onThe, wakes, zipFile } from "./wakeaudio.ts";
  import { openedByLink } from "./WakeAudioLink.svelte";

  let stage = $state<"idle" | "keep" | "starting" | "download" | "downloading">("idle");
  let error = $state<string | null>(null);
  let confirmingOff = $state(false);
  let group = $state<Group>();

  const s = $derived(device.status);
  const kept = $derived(s?.wakeAudio);
  const clips = $derived([...(kept?.wakes ?? [])].reverse());
  const live = $derived(device.link === "live");
  const now = $derived(new Date(device.now));
  const paused = $derived({ muted: !!s?.muted, ringBrightness: s?.settings?.ledBrightness ?? 100 });
  const passwordSet = $derived(security.state?.passwordSet);
  const ends = $derived(kept && !kept.waitingForClock ? endsAt(kept, device.receivedAt, now) : "");

  onMount(() => {
    void security.refresh();
    if (!openedByLink()) return;
    void tick().then(() => {
      group?.focusTitle();
      document.activeElement?.closest("section")?.scrollIntoView();
    });
  });

  // Another browser turned it off, or the 7 days ended: what waited here for
  // the kept audio has nothing to wait for.
  $effect(() => {
    if (!s || kept) return;
    confirmingOff = false;
    if (stage !== "download") return;
    stage = "idle";
    error = "Keeping the audio of wakes was turned off, so there is nothing to download.";
  });

  /** Run a call; its refusal shows under the rows. */
  async function call(busy: "starting" | "downloading", run: () => Promise<void>) {
    stage = busy;
    error = null;
    try {
      await run();
    } catch (e) {
      error = errorSentence(e);
    }
    stage = "idle";
  }

  const start = (grant: string) =>
    call("starting", async () => {
      await client.startKeepingWakeAudio({ grant });
      toasts.show("The satellite keeps the audio of wakes for 7 days from now.");
    });
  const stop = () => call("starting", async () => void (await client.stopKeepingWakeAudio({})));

  const download = (grant: string) =>
    call("downloading", async () => {
      const got = (await client.downloadWakeAudio({ grant })).clips;
      const name = s?.name || "pinna";
      const blob = new Blob([clipsZip(name, got) as BlobPart], { type: "application/zip" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = zipFile(name, new Date());
      a.click();
      URL.revokeObjectURL(url);
      toasts.show(`Downloaded the audio of ${wakes(got.length)}.`);
    });

  function ask(what: "keep" | "download") {
    error = null;
    stage = what;
  }

  function toggle(on: boolean) {
    if (on) ask("keep");
    else if (clips.length) confirmingOff = true;
    else void stop();
  }
</script>

<Group title="Audio of wakes" bind:this={group}>
  {#snippet aside()}{#if clips.length}{clips.length}{/if}{/snippet}
  <SwitchRow
    id="keep-wake-audio"
    label="Keep the audio of wakes"
    hint={keepHint(kept, paused, device.receivedAt, now)}
    checked={!!kept}
    disabled={!live || !passwordSet}
    busy={stage !== "idle"}
    {toggle}
  />
  {#if passwordSet === false}
    <div class="pn-row is-stack">
      <div class="pn-notice" data-tone="caution">
        <Icon name="alert" class="pn-icon pn-notice-icon" />
        <div class="pn-notice-body">
          <p class="pn-notice-title">Keeping the audio of wakes needs a dashboard password.</p>
          <p><a href="#/system/password">Set a password under System › Password and tokens</a></p>
        </div>
      </div>
    </div>
  {/if}
  {#if stage === "keep"}
    <div class="pn-row is-stack">
      <ConfirmAtSatellite
        purpose={ConfirmationPurpose.KEEP_WAKE_AUDIO}
        ongrant={(grant) => void start(grant)}
        oncancel={() => (stage = "idle")}
      />
    </div>
  {/if}
  {#if kept}
    {#if stage !== "keep"}
      <div class="pn-row">
        <div class="pn-row-text">
          <span class="pn-row-label">Start the 7 days again</span>
          <span id="extend-hint" class="pn-row-hint">
            The audio that is there stays, each wake for 7 days at most. You press Action on the satellite.
          </span>
        </div>
        <button
          class="pn-btn"
          type="button"
          disabled={!live || kept.waitingForClock}
          aria-disabled={stage !== "idle" || undefined}
          aria-describedby="extend-hint"
          onclick={() => {
            if (stage === "idle") ask("keep");
          }}>Start again</button
        >
      </div>
    {/if}
    {#if stage === "download"}
      <div class="pn-row is-stack">
        <ConfirmAtSatellite
          purpose={ConfirmationPurpose.DOWNLOAD_WAKE_AUDIO}
          ongrant={(grant) => void download(grant)}
          oncancel={() => (stage = "idle")}
        />
      </div>
    {:else}
      <div class="pn-row">
        <div class="pn-row-text">
          <span class="pn-row-label">{clips.length ? `${wakes(clips.length)} kept` : "Nothing kept yet."}</span>
          <span id="download-hint" class="pn-row-hint">
            {#if clips.length}
              One ZIP file: “listen” has the whole clips, “train” the 2 seconds up to each wake. You press Action on
              the satellite. The audio stays there too.
            {:else}
              Each wake that starts a request here shows up below.
            {/if}
          </span>
        </div>
        <button
          class="pn-btn pn-btn-primary"
          type="button"
          disabled={!live || !clips.length}
          aria-disabled={stage !== "idle" || undefined}
          aria-describedby="download-hint"
          onclick={() => {
            if (stage === "idle") ask("download");
          }}
        >
          <Icon name="download" />{stage === "downloading" ? "Downloading…" : "Download"}
        </button>
      </div>
    {/if}
  {/if}
  {#if error}
    <div class="pn-row">
      <span class="pn-field-error" role="alert"><Icon name="alert" />{error}</span>
    </div>
  {/if}
  {#each clips as w (w.unixMs)}
    <div class="pn-row">
      <div class="pn-row-text">
        <span class="pn-row-label">{w.phrase || w.id} · {when(Number(w.unixMs), now)}</span>
      </div>
      <span class="pn-row-value">Score {w.score.toFixed(2)}</span>
    </div>
  {/each}
  {#snippet foot()}
    The audio is only in the satellite's memory: a restart deletes it, also the one after an update. It holds what
    people near the satellite said, so tell the people who live there, and don't post the files in public.
    <External href="{DOCS}wake-words/#keep-the-audio-of-wakes">How to train with it</External>
  {/snippet}
</Group>

<Confirm
  bind:open={confirmingOff}
  title="Stop keeping the audio of wakes?"
  action="Turn off and delete"
  danger
  confirm={stop}
>
  <p>This deletes the audio of {wakes(clips.length)} now. Download it first to keep it.</p>
  {#if ends}<p>Left on, it turns off by itself {onThe(ends)}.</p>{/if}
</Confirm>
