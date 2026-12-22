import { useRef, useState, type ChangeEvent, type DragEvent } from 'react';
import { ImagePlus, LoaderCircle, Star, Trash2, Upload } from 'lucide-react';
import { toast } from 'sonner';
import { POINT_RULES } from '@shared/constants';
import { errorMessage, uploadImage } from '@/lib/api';
import { cn } from '@/lib/cn';
import { fallbackToPlaceholder } from './utils';

const MAX_IMAGES = POINT_RULES.maxImages;
const MAX_MB = POINT_RULES.maxImageMb;
const MAX_BYTES = MAX_MB * 1024 * 1024;

const ALLOWED_EXTENSIONS: Record<string, string[]> = {
  'image/jpeg': ['.jpg', '.jpeg'],
  'image/png': ['.png'],
  'image/webp': ['.webp'],
  'image/gif': ['.gif'],
};

function validateImageFile(file: File): string | null {
  const mime = (file.type || '').split(';')[0].trim().toLowerCase();
  const extension = (file.name.match(/\.[^.]+$/) || [''])[0].toLowerCase();
  const allowedExtensions = ALLOWED_EXTENSIONS[mime];
  if (!allowedExtensions || !allowedExtensions.includes(extension)) {
    return '仅支持 JPG、PNG、WebP 或 GIF 图片，且文件扩展名需与类型一致';
  }
  if (file.size <= 0) return '图片文件为空，请重新选择';
  if (file.size > MAX_BYTES) return `图片超过 ${MAX_MB}MB，请压缩后再上传`;
  return null;
}

export interface ImageUploaderProps {
  images: string[];
  onChange: (next: string[]) => void;
  disabled?: boolean;
  /** Show the dashed zone in an error tone (validation failed on submit, etc.). */
  invalid?: boolean;
}

/**
 * Product image uploader: click / drag-drop, sequential `uploadImage` calls with progress,
 * cover selection (first image), remove, and strict client-side type & size checks.
 */
export function ImageUploader({ images, onChange, disabled = false, invalid = false }: ImageUploaderProps) {
  const inputRef = useRef<HTMLInputElement>(null);
  const dragDepthRef = useRef(0);
  const [uploading, setUploading] = useState(false);
  const [progress, setProgress] = useState<{ done: number; total: number; name: string } | null>(null);
  const [dragActive, setDragActive] = useState(false);

  const locked = uploading || disabled;
  const remaining = Math.max(0, MAX_IMAGES - images.length);
  const full = remaining <= 0;

  function openPicker() {
    if (locked || full) return;
    inputRef.current?.click();
  }

  async function handleFiles(fileList: FileList | File[]) {
    if (locked) return;
    const all = Array.from(fileList);
    if (all.length === 0) return;
    if (remaining <= 0) {
      toast.error(`最多上传 ${MAX_IMAGES} 张图片`);
      return;
    }

    const valid: File[] = [];
    const problems: string[] = [];
    for (const file of all) {
      const problem = validateImageFile(file);
      if (problem) problems.push(`「${file.name}」${problem}`);
      else valid.push(file);
    }
    for (const message of problems.slice(0, 3)) toast.error(message);
    if (problems.length > 3) toast.error(`另有 ${problems.length - 3} 张图片未通过校验`);
    if (valid.length === 0) return;

    let accepted = valid;
    if (valid.length > remaining) {
      accepted = valid.slice(0, remaining);
      toast.error(`最多上传 ${MAX_IMAGES} 张图片，已保留前 ${remaining} 张`);
    }

    setUploading(true);
    setProgress({ done: 0, total: accepted.length, name: accepted[0].name });
    // Upload controls are locked while uploading, so this snapshot stays authoritative.
    const base = images;
    const uploaded: string[] = [];
    let failed = 0;

    try {
      for (let index = 0; index < accepted.length; index += 1) {
        const file = accepted[index];
        setProgress({ done: index, total: accepted.length, name: file.name });
        try {
          const url = await uploadImage(file);
          uploaded.push(url);
          onChange([...base, ...uploaded]);
        } catch (err) {
          failed += 1;
          toast.error(`「${file.name}」上传失败：${errorMessage(err)}`);
        }
      }
      if (uploaded.length > 0) {
        if (failed === 0) {
          toast.success(
            `已上传 ${uploaded.length} 张图片${base.length === 0 ? '，第一张将作为封面' : ''}`,
          );
        } else {
          toast.success(`已上传 ${uploaded.length} 张图片，${failed} 张失败`);
        }
      }
    } finally {
      setUploading(false);
      setProgress(null);
    }
  }

  function handleInputChange(event: ChangeEvent<HTMLInputElement>) {
    const files = event.target.files;
    if (files && files.length > 0) void handleFiles(files);
    event.target.value = '';
  }

  function handleDragEnter(event: DragEvent<HTMLDivElement>) {
    event.preventDefault();
    if (locked) return;
    dragDepthRef.current += 1;
    setDragActive(true);
  }

  function handleDragOver(event: DragEvent<HTMLDivElement>) {
    event.preventDefault();
    if (!locked) event.dataTransfer.dropEffect = 'copy';
  }

  function handleDragLeave(event: DragEvent<HTMLDivElement>) {
    event.preventDefault();
    dragDepthRef.current = Math.max(0, dragDepthRef.current - 1);
    if (dragDepthRef.current === 0) setDragActive(false);
  }

  function handleDrop(event: DragEvent<HTMLDivElement>) {
    event.preventDefault();
    dragDepthRef.current = 0;
    setDragActive(false);
    if (locked) return;
    if (full) {
      toast.error(`最多上传 ${MAX_IMAGES} 张图片`);
      return;
    }
    const files = event.dataTransfer?.files;
    if (files && files.length > 0) void handleFiles(files);
  }

  function setCover(index: number) {
    if (locked || index <= 0 || index >= images.length) return;
    onChange([images[index], ...images.slice(0, index), ...images.slice(index + 1)]);
  }

  function removeAt(index: number) {
    if (locked) return;
    onChange(images.filter((_, position) => position !== index));
  }

  return (
    <div
      onDragEnter={handleDragEnter}
      onDragOver={handleDragOver}
      onDragLeave={handleDragLeave}
      onDrop={handleDrop}
      className={cn(
        'rounded-[20px] transition-shadow',
        dragActive && 'ring-2 ring-crimson-400 ring-offset-4 ring-offset-card',
      )}
    >
      <input
        ref={inputRef}
        type="file"
        accept="image/jpeg,image/png,image/webp,image/gif"
        multiple
        className="sr-only"
        aria-label="上传商品图片"
        tabIndex={-1}
        disabled={locked}
        onChange={handleInputChange}
      />

      {images.length === 0 && !uploading ? (
        <button
          type="button"
          onClick={openPicker}
          disabled={locked}
          aria-label="上传商品图片"
          className={cn(
            'group flex min-h-[168px] w-full flex-col items-center justify-center gap-2 rounded-[20px] border border-dashed px-5 py-8 text-center transition disabled:cursor-not-allowed disabled:opacity-60',
            invalid
              ? 'border-crimson-400 bg-crimson-50/40 hover:border-crimson-500 hover:bg-crimson-50/70'
              : 'border-line-strong bg-cream/45 hover:border-crimson-300 hover:bg-card',
            dragActive && 'border-crimson-500 bg-crimson-50/60',
          )}
        >
          <span className="grid h-12 w-12 place-items-center rounded-[16px] border border-line bg-card text-crimson-700 shadow-[0_10px_22px_-18px_rgba(62,39,23,.5)] transition group-hover:-translate-y-0.5">
            {dragActive ? <Upload size={20} aria-hidden /> : <ImagePlus size={20} aria-hidden />}
          </span>
          <span className="font-serif text-[16px] font-bold text-ink">
            {dragActive ? '松开鼠标，开始上传' : '点击上传商品图片'}
          </span>
          <span className="text-[11.5px] leading-relaxed text-muted">
            也可以把图片直接拖到这里 · 首图会作为封面展示
          </span>
          <span className="text-[10.5px] text-muted/80">
            支持 JPG / PNG / WebP / GIF，最多 {MAX_IMAGES} 张，单张不超过 {MAX_MB}MB
          </span>
        </button>
      ) : (
        <>
          <div className="grid grid-cols-3 gap-2.5 sm:grid-cols-4">
            {images.map((url, index) => (
              <div
                key={`${url}-${index}`}
                className="group relative aspect-square overflow-hidden rounded-[16px] border border-line bg-[#e9e1d4]"
              >
                <img
                  src={url || '/images/placeholder.svg'}
                  alt={`商品图片 ${index + 1}`}
                  onError={fallbackToPlaceholder}
                  className="h-full w-full object-cover"
                />
                {index === 0 ? (
                  <span className="absolute left-2 top-2 inline-flex items-center gap-1 rounded-full bg-crimson-700/92 px-2 py-1 text-[9.5px] font-semibold leading-none text-cream shadow-sm backdrop-blur-sm">
                    <Star size={9} className="fill-[#f3dea9] text-[#f3dea9]" aria-hidden /> 首图封面
                  </span>
                ) : (
                  <span className="absolute left-2 top-2 grid h-5 w-5 place-items-center rounded-full bg-ink/60 text-[10px] font-semibold leading-none text-cream backdrop-blur-sm">
                    {index + 1}
                  </span>
                )}
                <div className="absolute inset-x-0 bottom-0 flex items-center justify-end gap-1 bg-gradient-to-t from-ink/80 via-ink/35 to-transparent p-1.5 pt-5">
                  {index > 0 ? (
                    <button
                      type="button"
                      onClick={() => setCover(index)}
                      disabled={locked}
                      aria-label={`将第 ${index + 1} 张图片设为首图`}
                      title="设为首图"
                      className="inline-flex h-8 items-center gap-1 rounded-full bg-cream/95 px-2 text-[10px] font-semibold text-ink shadow-sm transition hover:bg-white disabled:cursor-not-allowed disabled:opacity-50"
                    >
                      <Star size={11} aria-hidden />
                      <span className="hidden sm:inline">设首图</span>
                    </button>
                  ) : null}
                  <button
                    type="button"
                    onClick={() => removeAt(index)}
                    disabled={locked}
                    aria-label={`删除第 ${index + 1} 张图片`}
                    title="删除图片"
                    className="grid h-8 w-8 place-items-center rounded-full bg-cream/95 text-ink-soft shadow-sm transition hover:bg-white hover:text-crimson-700 disabled:cursor-not-allowed disabled:opacity-50"
                  >
                    <Trash2 size={13} aria-hidden />
                  </button>
                </div>
              </div>
            ))}

            {uploading ? (
              <div
                role="status"
                aria-live="polite"
                className="flex aspect-square flex-col items-center justify-center gap-2 rounded-[16px] border border-dashed border-crimson-300 bg-crimson-50/60 px-2 text-center"
              >
                <LoaderCircle size={20} className="animate-spin text-crimson-600" aria-hidden />
                <span className="text-[10.5px] font-medium text-crimson-700">
                  上传中 {(progress?.done ?? 0) + 1}/{progress?.total ?? 1}
                </span>
                <span className="w-full truncate text-[9.5px] text-muted">{progress?.name ?? ''}</span>
              </div>
            ) : !full ? (
              <button
                type="button"
                onClick={openPicker}
                disabled={locked}
                aria-label="继续添加商品图片"
                className="group flex aspect-square flex-col items-center justify-center gap-1.5 rounded-[16px] border border-dashed border-line-strong bg-cream/45 text-muted transition hover:border-crimson-300 hover:bg-card hover:text-crimson-700 disabled:cursor-not-allowed disabled:opacity-50"
              >
                <span className="grid h-9 w-9 place-items-center rounded-full border border-line bg-card transition group-hover:-translate-y-0.5">
                  <ImagePlus size={16} aria-hidden />
                </span>
                <span className="text-[11px] font-medium">继续添加</span>
                <span className="text-[9.5px] text-muted/80">还可上传 {remaining} 张</span>
              </button>
            ) : null}
          </div>
          <div className="mt-2.5 flex flex-wrap items-center justify-between gap-x-3 gap-y-1 text-[10.5px] text-muted">
            <span className="inline-flex items-center gap-1.5">
              <Upload size={11} aria-hidden /> 也可以把图片拖到这里上传
            </span>
            <span>
              已上传 {images.length}/{MAX_IMAGES} 张{full ? ' · 已达上限' : ''} · 点星标可设为首图
            </span>
          </div>
          {uploading ? (
            <p className="mt-2 text-[10.5px] text-muted">正在逐张上传，请稍候，全部完成后会自动出现在预览里。</p>
          ) : null}
        </>
      )}
    </div>
  );
}
