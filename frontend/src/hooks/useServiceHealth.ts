import { useCallback, useEffect, useRef, useState } from "react";

import { getHealthStatus } from "../api/client";

export type ServiceHealth = "checking" | "online" | "offline";

export function useServiceHealth() {
  const [status, setStatus] = useState<ServiceHealth>("checking");
  const controllerRef = useRef<AbortController | null>(null);

  const check = useCallback(async () => {
    controllerRef.current?.abort();
    const controller = new AbortController();
    controllerRef.current = controller;
    setStatus("checking");
    try {
      await getHealthStatus(controller.signal);
      if (controllerRef.current === controller) setStatus("online");
    } catch (error) {
      if (
        controllerRef.current === controller &&
        !(error instanceof DOMException && error.name === "AbortError")
      ) {
        setStatus("offline");
      }
    }
  }, []);

  useEffect(() => {
    void check();
    return () => controllerRef.current?.abort();
  }, [check]);

  return { status, check };
}
