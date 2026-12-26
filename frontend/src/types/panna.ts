export type PannaView = 'cover' | 'flyleaf' | 'reading' | 'map' | 'index';

export type DotState = 'listening' | 'thinking' | 'speaking' | 'paused' | 'sleeping' | 'reconnecting';

export type AppStateName = 'READING' | 'PAUSED' | 'SPEAKING' | 'CONFIRM_CLOSE' | 'RECALL';

export type LineStatus = 'pending' | 'story' | 'fading';

export type IntentName =
  | 'story'
  | 'explain'
  | 'change_language'
  | 'who_is'
  | 'fix_name'
  | 'define_word'
  | 'create_page'
  | 'go_to_index'
  | 'pause'
  | 'resume'
  | 'close';

export type ExplanationLanguage =
  | 'hi-IN'
  | 'bn-IN'
  | 'gu-IN'
  | 'kn-IN'
  | 'ml-IN'
  | 'mr-IN'
  | 'od-IN'
  | 'pa-IN'
  | 'ta-IN'
  | 'te-IN'
  | 'en-IN';

export type TargetLanguage = ExplanationLanguage | 'unsupported';

export interface TranscriptLine {
  id: string;
  text: string;
  pauseMs: number;
  timestamp: string;
  status: LineStatus;
}

export interface PageRecord {
  id: string;
  pageNumber: number;
  title: string;
  lines: TranscriptLine[];
  createdAt: string;
  updatedAt: string;
}

export interface HealthResponse {
  status: 'ok';
  has_api_key: boolean;
  sarvam_stt_model: 'saaras:v4';
  phase: 1 | 2 | 3 | 4;
}

export interface TranscriptEvent {
  type: 'partial' | 'final';
  text: string;
  pause_ms: number;
  language_code?: string | null;
  language_probability?: number | null;
  timestamp: string;
}

export interface StatusEvent {
  type: 'status';
  status: 'connected' | 'reconnecting' | 'error';
  message?: string;
  timestamp: string;
}

export interface ErrorEvent {
  type: 'error';
  code: string;
  message: string;
  timestamp: string;
}

export type ServerEvent = TranscriptEvent | StatusEvent | ErrorEvent;

export type SttMode = 'codemix' | 'transcribe';

export type ClientControlMessage =
  | { type: 'init'; session_id: string; keyterms?: string[]; language_code?: string; mode?: SttMode }
  | { type: 'ping' }
  | { type: 'update_keyterms'; keyterms: string[]; language_code?: string }
  | { type: 'update_stt_config'; language_code?: string; mode?: SttMode };

export interface IntentRequest {
  session_id: string;
  current_sentence: string;
  previous_two_sentences: string[];
  recent_context?: string[];
  pause_ms: number;
  app_state: AppStateName;
  companion_name?: string;
  detected_language?: string | null;
  language_probability?: number | null;
}

export interface IntentResponse {
  intent: IntentName;
  raw_intent: IntentName;
  confidence: number;
  threshold: number;
  used_fallback: boolean;
  probabilities: Record<string, number>;
  target_language?: TargetLanguage | null;
  target_language_confidence?: number | null;
  target_character?: string | null;
  target_character_id?: string | null;
  target_character_confidence?: number | null;
  detected_language?: string | null;
  language_probability?: number | null;
}

export type RelationshipStatus = 'explicit' | 'inferred';

export interface SceneContext {
  location?: string | null;
  mood_or_time?: string | null;
  key_objects?: string[];
}

export interface StoryCharacter {
  id: string;
  canonical_name: string;
  aliases: string[];
  uncertain: boolean;
  short_bio: string;
  scene_location?: string | null;
  evidence_sentence_ids?: string[];
}

export interface StoryRelationship {
  from: string;
  to: string;
  label: string;
  status?: RelationshipStatus;
  confidence?: number;
  basis?: string;
  evidence_sentence_ids?: string[];
}

export interface StoryGraph {
  characters: StoryCharacter[];
  relationships: StoryRelationship[];
  events: string[];
  summary_lines: string[];
  archived_character_count?: number;
  scene_context?: SceneContext | null;
}

export interface StoryExplainResponse {
  session_id: string;
  explanation_language: ExplanationLanguage;
  story_graph: StoryGraph;
  locked_name_overrides: Record<string, string>;
  keyterms: string[];
  newly_processed_text: string;
  recovered_from_error?: boolean;
  warning?: string | null;
}

export interface StoryLanguageResponse {
  session_id: string;
  supported: boolean;
  changed: boolean;
  translated: boolean;
  explanation_language: ExplanationLanguage;
  requested_language: string;
  polite_message?: string | null;
  story_graph: StoryGraph;
  locked_name_overrides: Record<string, string>;
  keyterms: string[];
  recovered_from_error?: boolean;
  warning?: string | null;
}

export interface StoryWhoIsResponse {
  session_id: string;
  character_id?: string | null;
  canonical_name?: string | null;
  found: boolean;
  uncertain: boolean;
  explanation: string;
  explanation_language: ExplanationLanguage;
}

export interface StoryFixNameResponse {
  session_id: string;
  old_name: string;
  corrected_name: string;
  story_graph: StoryGraph;
  locked_name_overrides: Record<string, string>;
  keyterms: string[];
  pushed_to_stt: boolean;
  pronunciation_hint?: string | null;
}

export interface DefineWordResponse {
  session_id: string;
  word: string;
  meaning: string;
  explanation_language: ExplanationLanguage;
  sentence_id?: string | null;
  recovered_from_error?: boolean;
}

export interface WordNote {
  word: string;
  meaning: string;
  language: ExplanationLanguage;
  sentenceId: string | null;
  lineId: string | null;
}

export interface ConfirmCloseResponse {
  decision: 'yes' | 'no' | 'unclear';
  confidence: number;
  explanation_language: ExplanationLanguage;
}

export interface RecallStartResponse {
  session_id: string;
  explanation_language: ExplanationLanguage;
  has_story: boolean;
  questions: string[];
  closing_message: string;
  recovered_from_error?: boolean;
}

export interface RecallFeedbackResponse {
  session_id: string;
  explanation_language: ExplanationLanguage;
  question_index: number;
  feedback: string;
  is_last: boolean;
  correct?: boolean;
  evidence_sentence_id?: string | null;
  recovered_from_error?: boolean;
}
