const supportedExtensions = [".wav", ".mp3", ".m4a"] as const;

const configuredMaxBytes = Number(
  import.meta.env.VITE_MAX_UPLOAD_SIZE_BYTES ?? 100 * 1024 * 1024,
);
export const MAX_AUDIO_FILE_BYTES =
  Number.isFinite(configuredMaxBytes) && configuredMaxBytes > 0
    ? configuredMaxBytes
    : 100 * 1024 * 1024;

export type FileValidationResult =
  | { valid: true }
  | { valid: false; message: string };

export function validateAudioFile(file: File): FileValidationResult {
  const normalizedName = file.name.trim().toLowerCase();
  const extension = normalizedName.slice(normalizedName.lastIndexOf("."));

  if (
    normalizedName === "" ||
    !supportedExtensions.includes(
      extension as (typeof supportedExtensions)[number],
    )
  ) {
    return {
      valid: false,
      message: "Chọn tệp âm thanh có định dạng WAV, MP3 hoặc M4A.",
    };
  }

  if (file.size <= 0) {
    return {
      valid: false,
      message: "Tệp âm thanh đang trống. Hãy chọn một tệp khác.",
    };
  }

  if (file.size > MAX_AUDIO_FILE_BYTES) {
    return {
      valid: false,
      message: `Tệp vượt quá giới hạn ${formatFileSize(MAX_AUDIO_FILE_BYTES)}. Hãy chọn tệp nhỏ hơn.`,
    };
  }

  return { valid: true };
}

export function formatFileSize(bytes: number): string {
  if (bytes < 1024 * 1024) {
    return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  }
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}
