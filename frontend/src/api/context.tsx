import { createContext, type ReactNode, useContext, useMemo } from "react";

import { type ApiClient, apiClient } from "./client";
import { createEndpoints, type Endpoints } from "./endpoints";

const ApiContext = createContext<Endpoints | null>(null);

export function ApiProvider({
  client = apiClient,
  children,
}: {
  client?: ApiClient;
  children: ReactNode;
}) {
  const endpoints = useMemo(() => createEndpoints(client), [client]);
  return <ApiContext.Provider value={endpoints}>{children}</ApiContext.Provider>;
}

export function useApi(): Endpoints {
  const value = useContext(ApiContext);
  if (!value) throw new Error("useApi muss innerhalb von <ApiProvider> verwendet werden.");
  return value;
}
