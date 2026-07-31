export type TranscriptEditOperation =
  | {
      operation: "update_segment";
      segment_id: string;
      text?: string;
      start_time?: number;
      end_time?: number;
    }
  | {
      operation: "split_segment";
      segment_id: string;
      split_time: number;
      left_text?: string;
      right_text?: string;
    }
  | {
      operation: "merge_segments";
      segment_ids: string[];
      text?: string;
    }
  | {
      operation: "undo";
      edit_id: string;
    };

export interface TranscriptEditBatchRequest {
  expected_revision: number;
  operations: TranscriptEditOperation[];
}

export interface TranscriptEditBatchResponse {
  meeting_id: string;
  revision: number;
  edit_id: string;
  segments: import("./api").TranscriptSegment[];
  deleted_segment_ids: string[];
  can_undo: boolean;
}
