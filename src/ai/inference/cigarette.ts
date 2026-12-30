import * as ort from 'onnxruntime-web/wasm';
import type { Detection } from '../../types';

const SIDE = 640;
const APP_BASE_URL = typeof window === 'undefined' ? '/' : import.meta.env.BASE_URL;
const MODEL_URL = `${APP_BASE_URL}models/cigarette_detector.onnx`;

ort.env.wasm.numThreads = 1;
ort.env.wasm.proxy = false;

let sessionPromise: Promise<ort.InferenceSession> | null = null;

type FrameInfo = {
  tensor: Float32Array;
  width: number;
  height: number;
  ratio: number;
  left: number;
  top: number;
};

function getSize(source: CanvasImageSource) {
  const item = source as CanvasImageSource & {
    videoWidth?: number;
    videoHeight?: number;
    naturalWidth?: number;
    naturalHeight?: number;
    width: number;
    height: number;
  };
  const width = item.videoWidth || item.naturalWidth || item.width;
  const height = item.videoHeight || item.naturalHeight || item.height;
  if (!width || !height) throw new Error('Cigarette detector received an empty frame.');
  return { width, height };
}

function prepareFrame(source: CanvasImageSource): FrameInfo {
  const { width, height } = getSize(source);
  const ratio = Math.min(SIDE / width, SIDE / height);
  const scaledWidth = Math.round(width * ratio);
  const scaledHeight = Math.round(height * ratio);
  const left = Math.round((SIDE - scaledWidth) / 2 - 0.1);
  const top = Math.round((SIDE - scaledHeight) / 2 - 0.1);

  const canvas = document.createElement('canvas');
  canvas.width = SIDE;
  canvas.height = SIDE;
  const context = canvas.getContext('2d', { willReadFrequently: true });
  if (!context) throw new Error('Canvas is unavailable for cigarette detection.');

  context.fillStyle = 'rgb(114,114,114)';
  context.fillRect(0, 0, SIDE, SIDE);
  context.imageSmoothingEnabled = true;
  context.imageSmoothingQuality = 'low';
  context.drawImage(source, left, top, scaledWidth, scaledHeight);

  const pixels = context.getImageData(0, 0, SIDE, SIDE).data;
  const plane = SIDE * SIDE;
  const tensor = new Float32Array(3 * plane);

  for (let i = 0; i < plane; i++) {
    tensor[i] = pixels[i * 4] / 255;
    tensor[plane + i] = pixels[i * 4 + 1] / 255;
    tensor[plane * 2 + i] = pixels[i * 4 + 2] / 255;
  }

  return { tensor, width, height, ratio, left, top };
}

async function createCigaretteSession(): Promise<ort.InferenceSession> {
  const response = await fetch(MODEL_URL);
  if (!response.ok) throw new Error(`Cigarette model download failed (${response.status}).`);

  const bytes = await response.arrayBuffer();
  const next = await ort.InferenceSession.create(bytes, {
    executionProviders: ['wasm'],
    graphOptimizationLevel: 'basic',
  });

  if (next.inputNames.length !== 1 || next.outputNames.length !== 1) {
    throw new Error('Cigarette model has an unexpected input/output layout.');
  }

  const input = next.inputMetadata[0];
  const output = next.outputMetadata[0];

  if (
    !input?.isTensor ||
    input.type !== 'float32' ||
    JSON.stringify(input.shape) !== JSON.stringify([1, 3, SIDE, SIDE])
  ) {
    throw new Error('Cigarette model input must be float32 [1,3,640,640].');
  }

  if (
    !output?.isTensor ||
    output.type !== 'float32' ||
    output.shape.length !== 3 ||
    !output.shape.includes(5) ||
    !output.shape.includes(8400)
  ) {
    throw new Error('Cigarette model output must contain 5 channels and 8400 predictions.');
  }

  return next;
}

function getSession() {
  if (!sessionPromise) sessionPromise = createCigaretteSession();
  return sessionPromise;
}

function intersectionOverUnion(a: number[], b: number[]) {
  const x1 = Math.max(a[0], b[0]);
  const y1 = Math.max(a[1], b[1]);
  const x2 = Math.min(a[2], b[2]);
  const y2 = Math.min(a[3], b[3]);
  const intersection = Math.max(0, x2 - x1) * Math.max(0, y2 - y1);
  const areaA = (a[2] - a[0]) * (a[3] - a[1]);
  const areaB = (b[2] - b[0]) * (b[3] - b[1]);
  return intersection / (areaA + areaB - intersection + 1e-9);
}

function decodeCigarettes(data: Float32Array, dims: readonly number[], frame: FrameInfo): Detection[] {
  const channelFirst = dims[1] === 5;
  const channels = channelFirst ? dims[1] : dims[2];
  const rows = channelFirst ? dims[2] : dims[1];

  if (channels !== 5 || rows !== 8400) {
    throw new Error(`Unexpected cigarette output dimensions: [${dims.join(',')}].`);
  }

  const at = (row: number, column: number) =>
    channelFirst ? data[column * rows + row] : data[row * channels + column];

  const candidates: { box: number[]; score: number }[] = [];

  for (let row = 0; row < rows; row++) {
    const score = at(row, 4);
    if (score < 0.25) continue;

    const cx = at(row, 0);
    const cy = at(row, 1);
    const width = at(row, 2);
    const height = at(row, 3);

    let x1 = (cx - width / 2 - frame.left) / frame.ratio;
    let y1 = (cy - height / 2 - frame.top) / frame.ratio;
    let x2 = (cx + width / 2 - frame.left) / frame.ratio;
    let y2 = (cy + height / 2 - frame.top) / frame.ratio;

    x1 = Math.max(0, Math.min(frame.width, x1));
    y1 = Math.max(0, Math.min(frame.height, y1));
    x2 = Math.max(0, Math.min(frame.width, x2));
    y2 = Math.max(0, Math.min(frame.height, y2));

    if (x2 > x1 && y2 > y1) candidates.push({ box: [x1, y1, x2, y2], score });
  }

  candidates.sort((a, b) => b.score - a.score);
  const kept: typeof candidates = [];

  for (const item of candidates) {
    if (kept.every(other => intersectionOverUnion(item.box, other.box) <= 0.45)) {
      kept.push(item);
    }
    if (kept.length >= 100) break;
  }

  const timestamp = new Date().toISOString();
  return kept.map(({ box: [x1, y1, x2, y2], score }) => ({
    type: 'smoking',
    confidence: Math.max(0, Math.min(1, score)),
    x: x1 / frame.width,
    y: y1 / frame.height,
    width: (x2 - x1) / frame.width,
    height: (y2 - y1) / frame.height,
    timestamp,
  }));
}

export async function detectCigarette(source: CanvasImageSource): Promise<Detection[]> {
  const session = await getSession();
  const frame = prepareFrame(source);
  const input = new ort.Tensor('float32', frame.tensor, [1, 3, SIDE, SIDE]);
  const result = await session.run({ [session.inputNames[0]]: input });
  const output = result[session.outputNames[0]];

  if (!(output.data instanceof Float32Array)) {
    throw new Error('Cigarette model returned a non-float32 output.');
  }

  return decodeCigarettes(output.data, output.dims, frame);
}
