export type JobStatus = "pending" | "running" | "completed" | "failed";
export type MeetingStatus = "pending" | "processing" | "completed" | "failed";
export type TranscriptExportFormat = "txt" | "srt" | "json";

export interface MeetingUploadResponse {
  meeting_id: string;
  job_id: string;
  status: "pending";
  stage: "queued";
  progress: 0;
}

export interface MeetingSummary {
  id: string;
  title: string | null;
  original_filename: string;
  duration_seconds: number | null;
  status: MeetingStatus;
  current_stage: string | null;
  progress: number | null;
  error_code: string | null;
  error_message: string | null;
  segment_count: number;
  created_at: string;
  updated_at: string;
  completed_at: string | null;
  processing_duration_seconds: number | null;
  archived_at?: string | null;
}

export interface MeetingArchiveResponse {
  meeting_id: string;
  archived_at: string | null;
}

export interface JobError {
  code: string;
  message: string;
}

export interface JobStatusResponse {
  job_id: string;
  meeting_id: string;
  status: JobStatus;
  stage: string;
  progress: number;
  error: JobError | null;
}

export interface TranscriptSegment {
  id: string;
  sequence_number: number;
  start_time: number;
  end_time: number;
  text: string;
  original_text: string;
  is_edited: boolean;
  updated_at: string;
}

export interface TranscriptResponse {
  meeting_id: string;
  language: string;
  model: string;
  segments: TranscriptSegment[];
}
