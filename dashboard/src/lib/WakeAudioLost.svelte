<!-- What a restart, or the end of every session, does to the kept audio of
     wakes (ADR 0051), and the way to save it. Nothing while that loses nothing. -->
<script lang="ts">
  import { device } from "./device.svelte.ts";
  import { lost } from "./wakeaudio.ts";
  import WakeAudioLink from "./WakeAudioLink.svelte";

  let { by }: { by: "restart" | "sessions" } = $props();

  const kept = $derived(device.status?.wakeAudio);
  const text = $derived(lost(kept, by));
</script>

{#if text}
  <p>
    {text}
    {#if kept?.wakes.length}<WakeAudioLink>Download it first</WakeAudioLink> to keep it.{/if}
  </p>
{/if}

<style>
  p {
    margin: 0;
    color: var(--caution);
    font-weight: 650;
  }
</style>
