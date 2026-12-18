import { useCallback, useEffect, useRef, useState } from 'react';
import { transcribeAudio } from '../lib/api';
import { unlockAudio, useTtsStore } from '../lib/tts';
import { recordingFilename } from './useSpeech';

/**
 * Hands-free conversation: listen → (you stop talking) → transcribe → send →
 * SHIELD speaks the reply → listen again.
 *
 * The microphone stream stays open while the mode is on (one permission
 * prompt), but audio is recorded only while listening — never while SHIELD
 * is speaking. Everything is transcribed on the Mac.
 */
export type ConversationPhase = 'off' | 'listening' | 'hearing' | 'transcribing' | 'thinking' | 'speaking';

/** Why the conversation last ended: shown as "tap to talk" again. */
export type EndReason = '' | 'stopped' | 'quiet' | 'standby' | 'hidden' | 'error';

export const STOP_WORDS = /^(?:ok(?:ay)?[,.]?\s+)?(stop|goodbye|bye|that'?s all|that is all|thank you,? that'?s all|end conversation|stop listening)[.!]?$/i;

/** Speech is louder than this (RMS of the time-domain signal, 0..1). */
const SPEECH_LEVEL = 0.035;
const SILENCE_AFTER_SPEECH_MS = 1300;
const NO_SPEECH_TIMEOUT_MS = 9000;
const MAX_UTTERANCE_MS = 45000;
/** Hands-free: after Sam answers, a follow-up needn't say "Sam" for this long. */
export const FOLLOW_UP_MS = 30000;
/** Hands-free: rest after this long with nothing said to Sam (each sentence
 * heard is transcribed on the Mac, so a TV in the room would keep it busy). */
export const STANDBY_AFTER_MS = 5 * 60 * 1000;
/** Shorter than this is a click or a cough, not speech. */
const MIN_SPEECH_MS = 350;

/** The assistant's names. Whisper sometimes hears "Sam" as "Sammy" or "Psalm". */
export const ASSISTANT_NAME = /\b(?:sam|samantha|sammy|psalm|salm)\b/i;

/** Was this said to the assistant ("Hey Sam, …", "…, Samantha?")? */
export function isAddressed(text: string): boolean {
  return ASSISTANT_NAME.test(text);
}

export function isStopPhrase(text: string): boolean {
  // "Bye Sam", "Thanks Samantha, that's all" count too.
  const withoutName = text
    .replace(/(?:^|[\s,])(?:hey\s+|thanks?,?\s+)?(?:sam|samantha|sammy)\b[,.!]?/gi, ' ')
    .replace(/\s+/g, ' ')
    .trim();
  return STOP_WORDS.test(text.trim()) || (withoutName !== text.trim() && STOP_WORDS.test(withoutName));
}

interface Options {
  /** Send the transcribed question. Resolves when the reply has finished streaming. */
  onUtterance: (text: string) => Promise<{ id: string; content: string } | null>;
  onError?: (message: string) => void;
  /** True when only speech that says "Sam" should be answered. */
  needsName?: () => boolean;
  /** Hands-free: stay on while the app is open (until "stop" or standby),
   * answering speech that says "Sam" or follows up on Sam's last reply. */
  stayOn?: () => boolean;
}

/** Should this sentence be answered? Pure, for tests. */
export function shouldAnswer(
  text: string,
  { needsName, stayOn, now, followUpUntil }: { needsName: boolean; stayOn: boolean; now: number; followUpUntil: number },
): boolean {
  if (isAddressed(text)) return true;
  if (stayOn) return now < followUpUntil;
  return !needsName;
}

export function useConversation({ onUtterance, onError, needsName, stayOn }: Options) {
  const [phase, setPhase] = useState<ConversationPhase>('off');
  const [ended, setEnded] = useState<EndReason>('');
  const wakeLock = useRef<{ release: () => Promise<void> } | null>(null);
  const followUpUntil = useRef(0);
  const lastForSam = useRef(0);
  const [level, setLevel] = useState(0);
  const active = useRef(false);
  const stream = useRef<MediaStream | null>(null);
  const context = useRef<AudioContext | null>(null);
  const analyser = useRef<AnalyserNode | null>(null);
  const loop = useRef<number | null>(null);
  const misses = useRef(0);

  const release = useCallback(() => {
    wakeLock.current?.release().catch(() => {});
    wakeLock.current = null;
    if (loop.current) cancelAnimationFrame(loop.current);
    loop.current = null;
    stream.current?.getTracks().forEach((t) => t.stop());
    stream.current = null;
    context.current?.close().catch(() => {});
    context.current = null;
    analyser.current = null;
  }, []);

  const stop = useCallback((reason: EndReason = 'stopped') => {
    const wasActive = active.current;
    active.current = false;
    release();
    setPhase('off');
    setLevel(0);
    if (wasActive) setEnded(reason);
  }, [release]);

  useEffect(() => () => stop(), [stop]);

  // iPhone takes the microphone away when the app goes to the background;
  // end cleanly so coming back shows "tap to talk" instead of a dead mic.
  useEffect(() => {
    const onVisibility = () => {
      if (document.visibilityState === 'hidden' && active.current) stop('hidden');
    };
    document.addEventListener('visibilitychange', onVisibility);
    return () => document.removeEventListener('visibilitychange', onVisibility);
  }, [stop]);

  /** Record one utterance; resolves with the audio, or null if nothing was said. */
  const record = useCallback((): Promise<Blob | null> => {
    return new Promise((resolve) => {
      const s = stream.current;
      const a = analyser.current;
      if (!s || !a) return resolve(null);
      const recorder = new MediaRecorder(s);
      const chunks: Blob[] = [];
      recorder.ondataavailable = (e) => e.data.size > 0 && chunks.push(e.data);
      const buffer = new Float32Array(a.fftSize);
      const started = performance.now();
      let spokeAt = 0;
      let lastVoice = 0;
      let finished = false;
      const finish = (keep: boolean) => {
        if (finished) return;
        finished = true;
        if (loop.current) cancelAnimationFrame(loop.current);
        loop.current = null;
        recorder.onstop = () => resolve(keep ? new Blob(chunks, { type: recorder.mimeType || 'audio/webm' }) : null);
        if (recorder.state !== 'inactive') recorder.stop();
        else resolve(null);
      };
      const tick = () => {
        if (!active.current) return finish(false);
        a.getFloatTimeDomainData(buffer);
        let sum = 0;
        for (let i = 0; i < buffer.length; i++) sum += buffer[i] * buffer[i];
        const rms = Math.sqrt(sum / buffer.length);
        setLevel(Math.min(1, rms * 8));
        const now = performance.now();
        if (rms > SPEECH_LEVEL) {
          if (!spokeAt) {
            spokeAt = now;
            setPhase('hearing');
          }
          lastVoice = now;
        }
        if (spokeAt && now - lastVoice > SILENCE_AFTER_SPEECH_MS) return finish(lastVoice - spokeAt >= MIN_SPEECH_MS);
        if (!spokeAt && now - started > NO_SPEECH_TIMEOUT_MS) return finish(false);
        if (now - started > MAX_UTTERANCE_MS) return finish(true);
        loop.current = requestAnimationFrame(tick);
      };
      recorder.start();
      loop.current = requestAnimationFrame(tick);
    });
  }, []);

  /** Wait until SHIELD has finished speaking (or never started). */
  const waitForSpeech = useCallback((): Promise<void> => {
    return new Promise((resolve) => {
      let began = useTtsStore.getState().state !== 'idle';
      const giveUp = setTimeout(() => {
        unsubscribe();
        resolve();
      }, began ? 300000 : 20000);
      const unsubscribe = useTtsStore.subscribe((s) => {
        if (s.state !== 'idle') began = true;
        if (began && s.state === 'idle') {
          clearTimeout(giveUp);
          unsubscribe();
          resolve();
        }
      });
    });
  }, []);

  const run = useCallback(async () => {
    let reason: EndReason = 'stopped';
    while (active.current) {
      const handsFree = !!stayOn?.();
      if (handsFree && Date.now() - lastForSam.current > STANDBY_AFTER_MS) {
        reason = 'standby';
        break;
      }
      setPhase('listening');
      const audio = await record();
      if (!active.current) break;
      if (!audio) {
        if (handsFree) continue; // stays on: silence costs nothing (nothing is sent)
        misses.current += 1;
        if (misses.current >= 2) {
          reason = 'quiet'; // quiet for a while: end the conversation
          break;
        }
        continue;
      }
      misses.current = 0;
      setPhase('transcribing');
      let text = '';
      try {
        text = (await transcribeAudio(audio, recordingFilename(audio.type))).text.trim();
      } catch (e) {
        onError?.(e instanceof Error ? e.message : 'Transcription failed');
        reason = 'error';
        break;
      }
      if (!active.current) break;
      if (!text) continue;
      const now = Date.now();
      const answering = shouldAnswer(text, {
        needsName: !!needsName?.(),
        stayOn: !!stayOn?.(),
        now,
        followUpUntil: followUpUntil.current,
      });
      if (isStopPhrase(text) && (answering || isAddressed(text) || !stayOn?.())) break;
      // Other talk in the room is ignored.
      if (!answering) continue;
      lastForSam.current = now;
      setPhase('thinking');
      const reply = await onUtterance(text);
      if (!active.current) break;
      if (reply?.content) {
        setPhase('speaking');
        const tts = useTtsStore.getState();
        if (tts.speakingId !== reply.id) {
          tts.markAutoSpoken(reply.id);
          void tts.speak(reply.id, reply.content);
        }
        await waitForSpeech();
      }
      followUpUntil.current = Date.now() + FOLLOW_UP_MS;
      lastForSam.current = Date.now();
    }
    stop(reason);
  }, [needsName, onError, onUtterance, record, stop, stayOn, waitForSpeech]);

  const start = useCallback(async () => {
    if (active.current) return;
    if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === 'undefined') {
      onError?.('This browser cannot record audio.');
      return;
    }
    unlockAudio(); // inside the tap, so replies can play on iPhone
    try {
      stream.current = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
      });
      const Ctx = window.AudioContext || (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
      context.current = new Ctx();
      await context.current.resume();
      analyser.current = context.current.createAnalyser();
      analyser.current.fftSize = 2048;
      context.current.createMediaStreamSource(stream.current).connect(analyser.current);
    } catch {
      release();
      onError?.('Microphone access was denied.');
      return;
    }
    active.current = true;
    misses.current = 0;
    // Starting counts as talking to Sam: the first sentence needn't say "Sam".
    lastForSam.current = Date.now();
    followUpUntil.current = Date.now() + FOLLOW_UP_MS;
    setEnded('');
    // Keep the screen on while listening, so the phone doesn't lock mid-talk.
    try {
      const nav = navigator as Navigator & { wakeLock?: { request: (t: 'screen') => Promise<{ release: () => Promise<void> }> } };
      wakeLock.current = (await nav.wakeLock?.request('screen')) ?? null;
    } catch {
      wakeLock.current = null; // not supported or refused: carry on
    }
    void run();
  }, [onError, release, run]);

  const toggle = useCallback(() => (active.current ? stop() : start()), [start, stop]);

  return { phase, level, active: phase !== 'off', ended, start, stop, toggle };
}
