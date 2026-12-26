// Retry only the capability check. The page blobs stay in the scanner until submission.
export function discoverAgents(onReady: (agents: string[]) => void) {
  let stopped = false;
  let controller: AbortController;
  let retry: ReturnType<typeof setTimeout>;

  async function check() {
    controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 5000);
    try {
      const response = await fetch('/authoring-api/health', { signal: controller.signal });
      const data = response.ok && await response.json();
      if (Array.isArray(data?.agents) && data.agents.every((name: unknown) => typeof name === 'string')) {
        if (!stopped) onReady(data.agents);
        return;
      }
    } catch {
      // The service may be restarting. Older servers cannot guarantee manual mode.
    } finally {
      clearTimeout(timeout);
    }
    if (!stopped) retry = setTimeout(check, 3000);
  }

  void check();
  return () => {
    stopped = true;
    controller.abort();
    clearTimeout(retry);
  };
}
