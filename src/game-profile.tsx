import { callable } from "@decky/api";

export type Controller = "xbox-elite" | "ds5-edge" | "deck-uhid";
export type Button = "desktop" | "page" | "m1" | "m2";

const setActiveGame = callable<[number | null, string, boolean], unknown>("set_active_game");

export function watchActiveGame() {
  const running = new Map<number, Set<number>>();
  const missing = new Map<number, number>();
  const ended = new Set<number>();
  const bootstrapUntil = performance.now() + 4000;
  let closed = false;
  let delivered: {app: number | null; name: string; ambiguous: boolean} | undefined;
  let pending = Promise.resolve();
  let retry: ReturnType<typeof setTimeout>;
  let failures = 0;
  const publish = () => {
    const ambiguous = running.size > 1;
    const app = running.size === 1 ? running.keys().next().value ?? null : null;
    const name = app === null ? "" : globalThis.appStore?.GetAppOverviewByAppID?.(app)?.display_name ?? "";
    if (delivered?.app === app && delivered.name === name && delivered.ambiguous === ambiguous) return;
    const next = {app, name, ambiguous};
    delivered = next;
    pending = pending.then(async () => {
      if (!closed && delivered === next) {
        await setActiveGame(app, name, ambiguous);
        failures = 0;
      }
    }).catch(error => {
      if (!closed && delivered === next) {
        delivered = undefined;
        if (++failures <= 3) {
          clearTimeout(retry);
          retry = setTimeout(publish, 1000);
        }
      }
      console.warn("Legion Go 2 Controller:", error);
    });
  };
  const onLifetime = (event: {unAppID: number; nInstanceID: number; bRunning: boolean}) => {
    const app = event.unAppID >>> 0;
    if (!app) return;
    failures = 0;
    missing.delete(app);
    const instances = running.get(app) ?? new Set<number>();
    instances.delete(0); // Remove a placeholder from bootstrapping existing games.
    if (event.bRunning) {
      ended.delete(app);
      instances.add(event.nInstanceID);
      if (!running.has(app)) running.set(app, instances);
    } else {
      instances.delete(event.nInstanceID);
      if (!instances.size) {
        running.delete(app);
        ended.add(app);
      }
    }
    publish();
  };
  let subscription: {unregister: () => void} | undefined;
  try {
    subscription = globalThis.SteamClient?.GameSessions?.RegisterForAppLifetimeNotifications?.(onLifetime);
  } catch (error) {
    console.warn("Legion Go 2 Controller:", error);
  }

  // Reconcile lifetime events with Steam's running-app store. Non-Steam shortcuts
  // can disappear there without a matching instance-stop event.
  const reconcile = () => {
    const apps = globalThis.SteamUIStore?.RunningApps;
    if (!Array.isArray(apps)) return;
    const ids = new Set(apps.map(app => app.appid >>> 0).filter(Boolean));
    for (const id of ended) {
      if (!ids.has(id)) ended.delete(id);
    }
    for (const id of running.keys()) {
      if (ids.has(id)) {
        missing.delete(id);
      } else {
        const since = missing.get(id);
        if (since === undefined) missing.set(id, performance.now());
        else if (performance.now() - since >= 4000) {
          running.delete(id);
          missing.delete(id);
        }
      }
    }
    for (const id of Array.from(ids).reverse()) {
      if (!running.has(id) && !ended.has(id)) running.set(id, new Set([0]));
    }
    if (delivered !== undefined || running.size || performance.now() >= bootstrapUntil) publish();
  };
  reconcile();
  const timer = setInterval(reconcile, 2000);
  document.addEventListener("visibilitychange", reconcile);
  return () => {
    closed = true;
    subscription?.unregister();
    clearInterval(timer);
    clearTimeout(retry);
    document.removeEventListener("visibilitychange", reconcile);
  };
}
