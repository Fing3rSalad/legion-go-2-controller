import { addEventListener, callable, removeEventListener } from "@decky/api";

export type Controller = "xbox-elite" | "ds5-edge" | "deck-uhid";
export type Button = "desktop" | "page" | "m1" | "m2";

const setActiveGame = callable<[number | null, string, boolean, number, string], unknown>("set_active_game");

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
  let token = Date.now();
  const publish = (reason = "store") => {
    const ambiguous = running.size > 1;
    const app = running.size === 1 ? running.keys().next().value ?? null : null;
    const name = app === null ? "" : globalThis.appStore?.GetAppOverviewByAppID?.(app)?.display_name ?? "";
    if (delivered?.app === app && delivered.name === name && delivered.ambiguous === ambiguous) return;
    const next = {app, name, ambiguous};
    const generation = ++token;
    delivered = next;
    pending = pending.then(async () => {
      if (!closed && delivered === next) {
        await setActiveGame(app, name, ambiguous, generation, reason);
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
  // Keep the store fallback while a game can disappear silently, during
  // bootstrap, or when Steam does not provide lifetime notifications.
  let timer: ReturnType<typeof setInterval> | undefined;
  let subscription: {unregister: () => void} | undefined;
  function schedule() {
    if (closed) return;
    if (running.size || !subscription || performance.now() < bootstrapUntil) {
      timer ??= setInterval(reconcile, 2000);
    } else if (timer !== undefined) {
      clearInterval(timer);
      timer = undefined;
    }
  }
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
    publish("lifetime");
    schedule();
  };
  // Steam can leave helper instances alive after removing the whole app.
  // Match the exact publication so a late exit cannot close a new session.
  const removed = addEventListener<[number, number]>("game_removed", (app, generation) => {
    if (closed || generation !== token || delivered?.app !== app || !running.delete(app)) return;
    missing.delete(app);
    ended.add(app);
    publish("removed");
    schedule();
  });
  try {
    subscription = globalThis.SteamClient?.GameSessions?.RegisterForAppLifetimeNotifications?.(onLifetime);
  } catch (error) {
    console.warn("Legion Go 2 Controller:", error);
  }

  // Reconcile lifetime events with Steam's running-app store. Non-Steam shortcuts
  // can disappear there without a matching instance-stop event.
  function reconcile() {
    const apps = globalThis.SteamUIStore?.RunningApps;
    if (!Array.isArray(apps)) {
      schedule();
      return;
    }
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
    schedule();
  }
  reconcile();
  document.addEventListener("visibilitychange", reconcile);
  return () => {
    closed = true;
    removeEventListener("game_removed", removed);
    subscription?.unregister();
    if (timer !== undefined) clearInterval(timer);
    clearTimeout(retry);
    document.removeEventListener("visibilitychange", reconcile);
  };
}
