"use client";

import { Mic, MicOff, Send, Volume2, VolumeX } from "lucide-react";
import { FormEvent, RefObject, useState } from "react";
import { useSpeechInput } from "@/lib/speech";

interface Props {
  value: string;
  onChange: (value: string) => void;
  onSend: (text: string) => void;
  busy: boolean;
  placeholder: string;
  inputRef: RefObject<HTMLInputElement | null>;
  tts: { supported: boolean; enabled: boolean; toggle: () => void; cancel: () => void };
}

export default function Composer({ value, onChange, onSend, busy, placeholder, inputRef, tts }: Props) {
  const [lang, setLang] = useState<"en-US" | "en-IN">("en-IN");
  // The transcript lands in the box for review. It is never sent automatically,
  // because a misheard "yes" could place an order.
  const speech = useSpeechInput(onChange);
  const icon = "shrink-0 rounded-lg border p-2 sm:p-2.5 transition disabled:cursor-not-allowed disabled:opacity-40";

  function submit(event: FormEvent) {
    event.preventDefault();
    if (speech.listening) speech.stop();
    onSend(value);
  }

  return (
    <div className="border-t border-slate-800 p-3">
      {(speech.listening || speech.error) && (
        <p role="status" className={`mb-2 text-xs ${speech.error ? "text-rose-300" : "text-rose-200"}`}>
          {speech.error || "Listening… speak, then press Send."}
        </p>
      )}
      <form onSubmit={submit} className="flex items-center gap-1.5 sm:gap-2">
        <input
          ref={inputRef}
          value={value}
          onChange={(e) => onChange(e.target.value)}
          aria-label="Message Genie"
          maxLength={2000}
          placeholder={placeholder}
          className="min-w-0 flex-1 rounded-lg border border-slate-700 bg-slate-900 px-3 py-2.5 text-sm focus:border-orange-500 focus:outline-none"
        />
        <button
          type="button"
          onClick={() => setLang(lang === "en-IN" ? "en-US" : "en-IN")}
          disabled={!speech.supported || speech.listening}
          title="Voice input language: Hinglish (en-IN) or EN (en-US)"
          aria-label={`Voice input language: ${lang === "en-IN" ? "Hinglish" : "English"}`}
          className={`${icon} border-slate-700 px-2 text-xs text-slate-300`}
        >
          <span className="sm:hidden">{lang === "en-IN" ? "HI" : "EN"}</span>
          <span className="hidden sm:inline">{lang === "en-IN" ? "Hinglish" : "EN"}</span>
        </button>
        <button
          type="button"
          disabled={!speech.supported}
          aria-pressed={speech.listening}
          aria-label={speech.listening ? "Stop listening" : "Start voice input"}
          title={speech.supported ? "Voice ordering" : "Voice input is not supported in this browser"}
          onClick={() => {
            if (speech.listening) return speech.stop();
            tts.cancel();
            speech.start(lang);
          }}
          className={`${icon} ${
            speech.listening ? "animate-pulse border-red-500 bg-red-600 text-white" : "border-slate-700 text-slate-300"
          }`}
        >
          {speech.supported ? <Mic size={17} /> : <MicOff size={17} />}
        </button>
        <button
          type="button"
          disabled={!tts.supported}
          aria-pressed={tts.enabled}
          aria-label="Read replies aloud"
          title={tts.enabled ? "Voice reply on" : "Voice reply off"}
          onClick={tts.toggle}
          className={`${icon} ${tts.enabled ? "border-orange-500 text-orange-300" : "border-slate-700 text-slate-400"}`}
        >
          {tts.enabled ? <Volume2 size={17} /> : <VolumeX size={17} />}
        </button>
        <button disabled={busy || !value.trim()} aria-label="Send" className={`${icon} border-[#FF5722] bg-[#FF5722] text-white`}>
          <Send size={17} />
        </button>
      </form>
    </div>
  );
}
