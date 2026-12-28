import { useEffect, useState } from "react";

import type { DashboardSnapshot } from "../types";
import { api } from "./api";
import { getAdminToken } from "./session";

export type DashboardState = {
  snapshot?: DashboardSnapshot;
  disconnected: boolean;
};

export function useDashboard() {
  const [state, setState] = useState<DashboardState>({ disconnected: false });

  useEffect(() => {
    let active: AbortController | undefined;
    let stopped = false;
    let retry: number | undefined;
    let delay = 2000;

    async function listen(since?: string) {
      const controller = new AbortController();
      active = controller;
      const timeout = window.setTimeout(() => controller.abort(), since ? 70000 : 12000);
      try {
        const snapshot = await api.dashboard(getAdminToken(), since, controller.signal);
        if (stopped) return;
        if (!snapshot?.revision || !snapshot.services || !Array.isArray(snapshot.devices)
          || !Array.isArray(snapshot.apartments) || !Array.isArray(snapshot.activity)) {
          throw new Error("Invalid dashboard response");
        }
        setState({ snapshot, disconnected: false });
        delay = 2000;
        void listen(snapshot.revision);
      } catch {
        if (stopped) return;
        setState(previous => ({ ...previous, disconnected: true }));
        retry = window.setTimeout(() => void listen(), delay);
        delay = Math.min(delay * 2, 30000);
      } finally {
        window.clearTimeout(timeout);
      }
    }

    void listen();
    return () => {
      stopped = true;
      active?.abort();
      window.clearTimeout(retry);
    };
  }, []);

  return state;
}
