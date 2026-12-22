import { useEffect, useRef, useState } from "react";
import { Icon } from "./icons";

type RecognitionResult = { isFinal: boolean; 0: { transcript: string } };
type Recognition = {
  lang: string;
  onstart: (() => void) | null;
  onend: (() => void) | null;
  onresult: ((event: { results: ArrayLike<RecognitionResult> }) => void) | null;
  onerror: ((event: { error: string }) => void) | null;
  start(): void;
  stop(): void;
  abort(): void;
};
type SpeechWindow = Window & {
  SpeechRecognition?: new () => Recognition;
  webkitSpeechRecognition?: new () => Recognition;
};

export function VoiceComposer({ disabled, onTranscript }: {
  disabled: boolean;
  onTranscript: (text: string) => void;
}) {
  const current = useRef<Recognition | null>(null);
  const [language, setLanguage] = useState("en-IN");
  const [phase, setPhase] = useState<"idle" | "starting" | "listening" | "stopping">("idle");
  const [status, setStatus] = useState("");
  const active = phase !== "idle";

  useEffect(() => () => {
    const recognition = current.current;
    current.current = null;
    recognition?.abort();
  }, []);

  function start() {
    const browser = window as SpeechWindow;
    const SpeechRecognition = browser.SpeechRecognition ?? browser.webkitSpeechRecognition;
    if (!SpeechRecognition) {
      setStatus("Speech recognition is unavailable in this browser. You can type your order.");
      return;
    }
    let transcript = "";
    let recognition: Recognition;
    try {
      recognition = new SpeechRecognition();
    } catch {
      setStatus("The browser could not initialize speech recognition. You can type your order.");
      return;
    }
    current.current = recognition;
    const finish = (message: string) => {
      current.current = null;
      setPhase("idle");
      setStatus(message);
    };
    recognition.lang = language;
    recognition.onstart = () => {
      if (current.current === recognition) setPhase(phase => phase === "starting" ? "listening" : phase);
    };
    recognition.onresult = ({ results }) => {
      transcript = Array.from(results).filter(result => result.isFinal).map(result => result[0].transcript).join(" ").trim();
    };
    recognition.onend = () => {
      if (current.current !== recognition) return;
      if (transcript) onTranscript(transcript);
      finish(transcript ? "Stopped. Review and edit the transcript before sending." : "Stopped. No speech was recognized. Try again or type your order.");
    };
    recognition.onerror = ({ error }) => {
      if (current.current !== recognition) return;
      const message = {
        "not-allowed": "Microphone permission was denied.",
        "service-not-allowed": "Speech recognition permission was denied.",
        "audio-capture": "The browser could not access a microphone.",
        "no-speech": "No speech was recognized.",
        "language-not-supported": "The browser could not recognize speech in this language.",
      }[error] ?? "Speech recognition was interrupted.";
      finish(message + " You can retry or type your order.");
    };
    try {
      setPhase("starting");
      setStatus("");
      recognition.start();
    } catch {
      finish("The microphone could not start. You can type your order.");
    }
  }

  return <div className="voice-tools">
    <div className="controls voice-controls">
      <label><span className="sr-only">Voice language</span><select value={language} disabled={active || disabled} onChange={event => setLanguage(event.target.value)}>
        <option value="en-IN">English (India)</option>
        <option value="hi-IN">Hindi / Hinglish (India)</option>
      </select></label>
      {active ? <>
        <button type="button" className="secondary" disabled={phase !== "listening"} onClick={() => {
          setPhase("stopping");
          current.current?.stop();
        }}>Stop recording</button>
        <button type="button" className="secondary" onClick={() => {
          const recognition = current.current;
          current.current = null;
          recognition?.abort();
          setPhase("idle");
          setStatus("Recording cancelled.");
        }}>Cancel recording</button>
      </> : <button type="button" className="secondary voice-trigger" aria-label="Use microphone" aria-describedby="voice-privacy" disabled={disabled} onClick={start}><Icon name="mic" /> <span>Use microphone</span></button>}
    </div>
    <p id="voice-privacy">Your browser may send audio to its speech service. Genie receives the text you send.</p>
    <p role="status">{phase === "starting" ? "Starting microphone…" : phase === "listening" ? "Listening…" : phase === "stopping" ? "Stopping…" : status}</p>
  </div>;
}
