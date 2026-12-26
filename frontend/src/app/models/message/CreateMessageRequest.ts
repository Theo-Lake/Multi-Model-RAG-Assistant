export interface CreateMessageRequest {
  content: string;
  model?: string; // one OpenRouter model ID (a normal question, or the picked council answer)
  models?: string[]; // only for the AI Council: the two models that answer
  documentUrl?: string; // the uploaded PDF the question is about. Not set: MARP
}
