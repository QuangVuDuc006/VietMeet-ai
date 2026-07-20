export type JobStatus = "pending" | "running" | "completed" | "failed";

export interface MeetingUploadResponse {
  meeting_id: string;
  job_id: string;
  status: "pending";
  stage: "queued";
  progress: 0;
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
  sequence_number: number;
  start_time: number;
  end_time: number;
  text: string;
}

export interface TranscriptResponse {
  meeting_id: string;
  language: string;
  model: string;
  segments: TranscriptSegment[];
}
