<!-- A link to Audio of wakes, which is below the Recent wakes of its page: the
     section takes the focus when it appears. -->
<script module lang="ts">
  let asked = false;

  /** Whether one of these links opened the page. True once. */
  export function openedByLink(): boolean {
    const was = asked;
    asked = false;
    return was;
  }
</script>

<script lang="ts">
  import type { Snippet } from "svelte";

  let { children }: { children: Snippet } = $props();
</script>

<a href="#/voice/wake-word" onclick={() => (asked = true)}>{@render children()}</a>
