"use client";

import { useCallback, useEffect, useRef, useState } from "react";

interface SpeechAlternative {
  transcript: string;
}
interface SpeechResult {
  readonly length: number;
  [index: number]: SpeechAlternative;
}
interface SpeechResultEvent {
  results: { readonly length: number; [index: number]: SpeechResult };
}
interface SpeechRecognitionLike {
  lang: string;
  interimResults: boolean;
  continuous: boolean;
  onresult: ((event: SpeechResultEvent) => void) | null;
  onerror: ((event: { error: string }) => void) | null;
  onend: (() => void) | null;
  start(): void;
  stop(): void;
  abort(): void;
}
type SpeechRecognitionCtor = new () => SpeechRecognitionLike;

function recognitionCtor(): SpeechRecognitionCtor | null {
  if (typeof window === "undefined") return null;
  const w = window as unknown as {
    SpeechRecognition?: SpeechRecognitionCtor;
    webkitSpeechRecognition?: SpeechRecognitionCtor;
  };
  return w.SpeechRecognition ?? w.webkitSpeechRecognition ?? null;
}

export function useSpeechInput(onText: (text: string) => void) {
  const [supported, setSupported] = useState(false);
  const [listening, setListening] = useState(false);
  const [error, setError] = useState("");
  const active = useRef<SpeechRecognitionLike | null>(null);

  useEffect(() => {
    setSupported(recognitionCtor() !== null);
    return () => active.current?.abort();
  }, []);

  const stop = useCallback(() => active.current?.stop(), []);

  const start = useCallback(
    (lang: string) => {
      const Ctor = recognitionCtor();
      if (!Ctor) return;
      active.current?.abort();
      const recognition = new Ctor();
      recognition.lang = lang;
      recognition.interimResults = true;
      recognition.continuous = false;
      recognition.onresult = (event) => {
        let text = "";
        for (let i = 0; i < event.results.length; i++) text += event.results[i][0].transcript;
        onText(text);
      };
      recognition.onerror = (event) => {
        if (event.error === "aborted") return;
        setError(
          event.error === "not-allowed"
            ? "Microphone permission was denied."
            : event.error === "no-speech"
              ? "I did not hear anything."
              : "Voice input failed. Please type instead.",
        );
      };
      recognition.onend = () => {
        if (active.current === recognition) setListening(false);
      };
      active.current = recognition;
      setError("");
      try {
        recognition.start();
        setListening(true);
      } catch {
        setError("Voice input could not start.");
      }
    },
    [onText],
  );

  return { supported, listening, error, start, stop };
}

export function useSpeechOutput() {
  const [supported, setSupported] = useState(false);
  const [enabled, setEnabled] = useState(false);
  const enabledRef = useRef(false);

  const cancel = useCallback(() => {
    if (typeof window !== "undefined" && "speechSynthesis" in window) window.speechSynthesis.cancel();
  }, []);

  useEffect(() => {
    setSupported("speechSynthesis" in window);
    return cancel;
  }, [cancel]);

  const toggle = useCallback(() => {
    enabledRef.current = !enabledRef.current;
    setEnabled(enabledRef.current);
    if (!enabledRef.current) cancel();
  }, [cancel]);

  const speak = useCallback(
    (text: string) => {
      if (!enabledRef.current || !("speechSynthesis" in window) || !text) return;
      cancel();
      const spoken = text
        .replace(/₹\s?([\d,]+)/g, "$1 rupees")
        .replace(/[*_#`>]/g, "")
        .replace(/×/g, " times ");
      const utterance = new SpeechSynthesisUtterance(spoken);
      utterance.lang = /[\u0900-\u097F]/.test(spoken) ? "hi-IN" : "en-IN";
      window.speechSynthesis.speak(utterance);
    },
    [cancel],
  );

  return { supported, enabled, toggle, speak, cancel };
}
