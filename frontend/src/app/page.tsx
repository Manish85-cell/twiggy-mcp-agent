"use client";

import { useCallback, useEffect, useState } from "react";
import AuthScreen from "@/components/AuthScreen";
import ChatApp from "@/components/ChatApp";
import { load, save } from "@/lib/storage";

export default function Page() {
  const [ready, setReady] = useState(false);
  const [token, setToken] = useState<string | null>(null);
  const [notice, setNotice] = useState("");

  useEffect(() => {
    setToken(load<{ token: string }>("genie")?.token ?? null);
    setReady(true);
  }, []);

  const signIn = useCallback((next: string) => {
    save("genie", { token: next });
    setNotice("");
    setToken(next);
  }, []);

  const signOut = useCallback((message?: string) => {
    save("genie", null);
    save("genie.group", null);
    setNotice(message ?? "");
    setToken(null);
  }, []);

  if (!ready) return null;
  return token ? (
    <ChatApp key={token} token={token} onSignOut={signOut} />
  ) : (
    <AuthScreen notice={notice} onSignedIn={signIn} />
  );
}
