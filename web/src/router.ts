/** 极简哈希路由：不引入路由库，省一份首屏体积。 */

import { useEffect, useState } from "react";

export function useRoute(): string {
  const [hash, setHash] = useState(() => window.location.hash || "#/");
  useEffect(() => {
    const onChange = () => setHash(window.location.hash || "#/");
    window.addEventListener("hashchange", onChange);
    return () => window.removeEventListener("hashchange", onChange);
  }, []);
  const path = hash.replace(/^#/, "") || "/";
  return path.split("?")[0] || "/";
}

export function navigate(path: string): void {
  window.location.hash = path.startsWith("#") ? path : `#${path}`;
}

export function routeOf(hash: string): string {
  const path = hash.replace(/^#/, "") || "/";
  return path.split("?")[0] || "/";
}

/** 读取哈希路由里的查询串，例如 `#/numbers?manuscript=1&claim=7`。 */
export function useHashQuery(): URLSearchParams {
  const [search, setSearch] = useState(() => window.location.hash.split("?")[1] || "");
  useEffect(() => {
    const onChange = () => setSearch(window.location.hash.split("?")[1] || "");
    window.addEventListener("hashchange", onChange);
    return () => window.removeEventListener("hashchange", onChange);
  }, []);
  return new URLSearchParams(search);
}
