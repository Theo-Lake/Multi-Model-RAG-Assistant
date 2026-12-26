import { Injectable, inject } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { CreateMessageRequest } from '../models/message/CreateMessageRequest';
import { MessageResponse } from '../models/message/messageResponse';
import { environment } from '../../environments/environment';

@Injectable({ providedIn: 'root' })
export class MessageService {
  private http = inject(HttpClient);
  private baseUrl = `${environment.apiUrl}/chats`;

  getAllMessages(chatId: number) {
    return this.http.get<MessageResponse[]>(`${this.baseUrl}/${chatId}/messages`);
  }

  createMessage(request: CreateMessageRequest, chatId: number) {
    return this.http.post<MessageResponse[]>(`${this.baseUrl}/${chatId}/messages`, request);
  }

  askCouncil(request: CreateMessageRequest, chatId: number) {
    return this.http.post<MessageResponse[]>(`${this.baseUrl}/${chatId}/messages/council`, request);
  }

  // Sends a PDF to the document service, which indexes it. Questions can then use its url.
  uploadDocument(file: File) {
    const form = new FormData();
    form.append('file', file);
    return this.http.post<{ title: string; url: string }>(
      `${environment.documentServiceUrl}/documents/upload`,
      form,
    );
  }

  // Whether an uploaded PDF is indexed yet, and how many documents are still ahead of it.
  documentStatus(url: string) {
    return this.http.get<{ ready: boolean; ahead: number }>(
      `${environment.documentServiceUrl}/documents/status`,
      { params: { url } },
    );
  }
}
