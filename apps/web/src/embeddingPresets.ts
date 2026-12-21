// Text embeddings supported by the OpenAI-compatible endpoint, not multimodal APIs.
// OpenAI: https://developers.openai.com/api/docs/guides/embeddings
// DashScope: https://help.aliyun.com/en/model-studio/embedding
export type EmbeddingModelPreset = { id: string; fixedDimensions?: number; dimensions?: readonly number[]; maxDimensions?: number };
export type EmbeddingPreset = { baseUrl: string; defaultModel: string; models: readonly EmbeddingModelPreset[] };

export const embeddingPresets: Record<string, EmbeddingPreset> = {
  openai: {
    baseUrl: "https://api.openai.com/v1", defaultModel: "text-embedding-3-small",
    models: [
      { id: "text-embedding-3-small", maxDimensions: 1536 },
      { id: "text-embedding-3-large", maxDimensions: 3072 },
      { id: "text-embedding-ada-002", fixedDimensions: 1536 },
    ],
  },
  dashscope: {
    baseUrl: "https://dashscope.aliyuncs.com/compatible-mode/v1", defaultModel: "text-embedding-v4",
    models: [
      { id: "qwen3.7-text-embedding", dimensions: [256, 512, 768, 1024, 1536, 2048, 2560] },
      { id: "qwen3.7-text-embedding-flash", dimensions: [256, 512, 768, 1024] },
      { id: "text-embedding-v4", dimensions: [64, 128, 256, 512, 768, 1024, 1536, 2048] },
      { id: "text-embedding-v3", dimensions: [64, 128, 256, 512, 768, 1024] },
      { id: "text-embedding-v2", fixedDimensions: 1536 },
      { id: "text-embedding-v1", fixedDimensions: 1536 },
    ],
  },
  ollama: { baseUrl: "http://127.0.0.1:11434/v1", defaultModel: "", models: [] },
};
