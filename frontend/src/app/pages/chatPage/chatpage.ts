import { Component, computed, inject, OnInit, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { Button } from '../../components/button/button';
import { ChatInput } from '../../components/chatInput/chatInput';
import { IconButton } from '../../components/iconButton/iconButton';
import { MessageList } from '../../components/messageList/messageList';
import {
  COUNCIL_ID,
  COUNCIL_SIZE,
  MODEL_OPTIONS,
  ModelSelector,
  modelLabel,
} from '../../components/modelSelector/modelSelector';
import { PastConvo } from '../../components/pastConvo/pastConvo';
import { ChatMessage } from '../../types/chatMessages';
import { ChatService } from '../../services/chatService';
import { MessageService } from '../../services/messageService';
import { ChatResponse } from '../../models/chat/chatResponse';
import { MessageResponse } from '../../models/message/messageResponse';

const JUDGING_MESSAGE_MS = 2000;
// How often to ask whether an uploaded PDF is indexed yet.
const INDEXING_POLL_MS = 2000;

// Must match MessageService.NO_CONTEXT_MODEL in the orchestrator.
const NO_CONTEXT_MODEL = 'MARP Assistant';

@Component({
  selector: 'app-chat-page',
  imports: [Button, ChatInput, FormsModule, IconButton, MessageList, ModelSelector, PastConvo],
  templateUrl: './chatpage.html',
  styleUrl: './chatpage.css',
})
export class Chatpage implements OnInit {
  private chatService = inject(ChatService);
  private messageService = inject(MessageService);

  conversations = signal<ChatResponse[]>([]);
  selectedConversation = signal<number | null>(null);
  messages = signal<ChatMessage[]>([]);
  // The models that are still answering: one for a normal question, two for the AI Council.
  loadingModels = signal<string[]>([]);
  isLoading = computed(() => this.loadingModels().length > 0);

  selectedModel = signal(MODEL_OPTIONS[0].id);
  // The two models that answer when the AI Council is selected. Defaults to the first two.
  councilModels = signal<string[]>(MODEL_OPTIONS.slice(0, COUNCIL_SIZE).map((m) => m.id));
  isCouncil = computed(() => this.selectedModel() === COUNCIL_ID);

  // True while the AI Council's judge is (probably) choosing between the two answers.
  judging = signal(false);

  // The uploaded PDF that questions are about. null: MARP.
  source = signal<{ title: string; url: string } | null>(null);
  // Upload progress, errors and hints, shown under the upload box.
  sourceNotice = signal('');
  // True while a file is dragged over the upload box.
  draggingPdf = false;
  // While the uploaded PDF is being indexed: how many documents are ahead of it. null: ready.
  indexingAhead = signal<number | null>(null);
  isIndexing = computed(() => this.indexingAhead() !== null);
  indexingText = computed(() => {
    const ahead = this.indexingAhead();
    if (!ahead) {
      return 'Indexing your PDF...';
    }
    return `Indexing: ${ahead} ${ahead === 1 ? 'document' : 'documents'} ahead of yours`;
  });

  // New questions wait until the reply has arrived, (with the council) two models are ticked and
  // an uploaded PDF is indexed. The text box keeps what was typed meanwhile.
  canSend = computed(
    () =>
      !this.isLoading() &&
      !this.isIndexing() &&
      (!this.isCouncil() || this.councilModels().length === COUNCIL_SIZE),
  );

  selectedModelLabel = computed(() => {
    if (this.isCouncil()) {
      return this.councilModels().length === COUNCIL_SIZE ? 'AI Council' : 'AI Council (pick 2)';
    }
    return MODEL_OPTIONS.find((m) => m.id === this.selectedModel())?.label ?? 'Choose AI model';
  });

  sidebarOpen = true;
  modelSelectorOpen = false;
  isCreatingConversation = false;
  newConversationTitle = '';

  ngOnInit(): void {
    this.chatService.getAllChats().subscribe((chats) => this.conversations.set(chats));
  }

  startNewConversation(): void {
    this.useMarp();
    this.isCreatingConversation = true;
    this.newConversationTitle = '';
    this.messages.set([]);
    this.selectedConversation.set(null);
  }

  saveNewConversation(): void {
    const title = this.newConversationTitle.trim();
    if (!title) {
      return;
    }

    this.chatService.createChat({ title }).subscribe((chat) => {
      this.conversations.update((list) => [chat, ...list]);
      this.selectedConversation.set(chat.id);
    });

    this.isCreatingConversation = false;
    this.newConversationTitle = '';
  }

  selectConversation(id: number): void {
    this.selectedConversation.set(id);
    this.isCreatingConversation = false;

    this.messageService.getAllMessages(id).subscribe((list) => {
      this.messages.set(this.toChatMessages(list));
    });
  }

  deleteConversation(id: number): void {
    this.chatService.deleteChat(id).subscribe(() => {
      this.conversations.update((list) => list.filter((c) => c.id !== id));

      if (this.selectedConversation() === id) {
        this.selectedConversation.set(null);
        this.messages.set([]);
      }
    });
  }

  // Rename a chat. The sidebar shows the new name straight away, and goes back to the old one
  // if the orchestrator could not save it.
  renameConversation(id: number, title: string): void {
    const previous = this.conversations().find((c) => c.id === id)?.title;
    this.conversations.update((list) => list.map((c) => (c.id === id ? { ...c, title } : c)));

    this.chatService.updateChat(id, { title }).subscribe({
      next: (chat) => {
        this.conversations.update((list) => list.map((c) => (c.id === id ? chat : c)));
      },
      error: (err) => {
        console.error('Failed to rename conversation', err);
        if (previous !== undefined) {
          this.conversations.update((list) =>
            list.map((c) => (c.id === id ? { ...c, title: previous } : c)),
          );
        }
        alert('Could not rename the conversation. Please try again.');
      },
    });
  }

  // The value is cleared, so choosing the same file again still counts as a change.
  choosePdf(event: Event): void {
    const input = event.target as HTMLInputElement;
    const file = input.files?.[0];
    input.value = '';
    if (file) {
      this.uploadPdf(file);
    }
  }

  dropPdf(event: DragEvent): void {
    event.preventDefault();
    this.draggingPdf = false;
    const file = event.dataTransfer?.files[0];
    if (file) {
      this.uploadPdf(file);
    }
  }

  uploadPdf(file: File): void {
    this.sourceNotice.set(`Uploading ${file.name}...`);

    this.messageService.uploadDocument(file).subscribe({
      next: (uploaded) => {
        this.source.set(uploaded);
        this.sourceNotice.set('');
        this.indexingAhead.set(0);
        this.watchIndexing(uploaded.url);
      },
      error: (err) => {
        this.sourceNotice.set(`Upload failed: ${err.error?.detail ?? 'please try again.'}`);
      },
    });
  }

  // Asks every few seconds until the PDF is indexed. Stops when another source is chosen.
  private watchIndexing(url: string): void {
    this.messageService.documentStatus(url).subscribe({
      next: (status) => {
        if (this.source()?.url !== url) {
          return;
        }
        if (status.ready) {
          this.indexingAhead.set(null);
          return;
        }
        this.indexingAhead.set(status.ahead);
        setTimeout(() => this.watchIndexing(url), INDEXING_POLL_MS);
      },
      error: () => {
        if (this.source()?.url === url) {
          setTimeout(() => this.watchIndexing(url), INDEXING_POLL_MS);
        }
      },
    });
  }

  // Questions go to MARP again.
  useMarp(): void {
    this.source.set(null);
    this.sourceNotice.set('');
    this.indexingAhead.set(null);
  }

  sendMessage(text: string): void {
    if (this.canSend() == false) {
      return;
    }

    const chatId = this.selectedConversation();

    if (chatId !== null) {
      this.sendToChat(chatId, text);
      return;
    }
    this.chatService.createChat({ title: 'New chat' }).subscribe({
      next: (chat) => {
        this.conversations.update((list) => [chat, ...list]);
        this.selectedConversation.set(chat.id);
        this.sendToChat(chat.id, text);
      },
      error: () => this.showAssistantError('Could not start a new chat. Please try again.'),
    });
  }

  private sendToChat(chatId: number, text: string): void {
    const isFirstMessage = this.messages().length === 0;
    this.messages.update((list) => [...list, { text, role: 'user' }]);
    if (this.isCouncil()) {
      this.askCouncil(chatId, text, isFirstMessage);
      return;
    }

    const model = this.selectedModel();
    this.loadingModels.set([model]);

    const request = { content: text, model, documentUrl: this.source()?.url };
    this.messageService.createMessage(request, chatId).subscribe({
      next: (replies) => {
        const reply = replies.find((m) => m.role === 'assistant');
        if (reply) {
          this.messages.update((list) => [
            ...list,
            { text: reply.content, role: 'assistant', model: reply.model },
          ]);
        }
        this.loadingModels.set([]);
        if (isFirstMessage) {
          this.updateChatTitle(chatId);
        }
      },
      error: () =>
        this.showAssistantError(
          `Sorry, ${modelLabel(model)} could not respond. It may be rate-limited right now. Try again in a moment or pick another model.`,
        ),
    });
  }

  private updateChatTitle(chatId: number): void {
    this.chatService
      .getChatById(chatId)
      .subscribe((chat) =>
        this.conversations.update((list) => list.map((c) => (c.id === chatId ? chat : c))),
      );
  }

  // Turns orchestrator messages into chat bubbles. A council answer the judge did not pick gets no
  // bubble of its own: it is attached to the judge's choice, which always comes just before it.
  private toChatMessages(list: MessageResponse[]): ChatMessage[] {
    const result: ChatMessage[] = [];

    for (const m of list) {
      const previous = result[result.length - 1];

      if (m.judgesChoice === false && previous) {
        previous.otherAnswer = { text: m.content, model: m.model };
      } else {
        result.push({
          text: m.content,
          role: m.role,
          model: m.role === 'assistant' ? m.model : undefined,
        });
      }
    }

    return result;
  }

  // AI Council: two models answer, then a judge model picks the better one. The orchestrator saves both.
  private askCouncil(chatId: number, text: string, isFirstMessage: boolean): void {
    const asked = this.councilModels();
    this.loadingModels.set(asked);

    const request = { content: text, models: asked, documentUrl: this.source()?.url };
    this.messageService.askCouncil(request, chatId).subscribe({
      next: (replies) => {
        if (isFirstMessage) {
          this.updateChatTitle(chatId);
        }

        // The question is already on screen, so only the answers are added.
        const [answer] = this.toChatMessages(replies.filter((m) => m.role === 'assistant'));
        const shown = this.messages();

        const showAnswer = () => {
          this.judging.set(false);
          this.loadingModels.set([]);
          // Skip it if another chat was opened, or this one was reloaded with the answer in it.
          if (answer && this.selectedConversation() === chatId && this.messages() === shown) {
            this.messages.update((list) => [...list, answer]);
          }
        };

        if (answer?.otherAnswer) {
          // Both models are done: show the judge for a moment, then its choice.
          this.judging.set(true);
          setTimeout(showAnswer, JUDGING_MESSAGE_MS);
          return;
        }

        // Only one model answered, so there was nothing to judge: say which one failed.
        if (answer && answer.model !== NO_CONTEXT_MODEL) {
          const failed = asked
            .filter((m) => m !== answer.model)
            .map(modelLabel)
            .join(' and ');
          answer.notice = `${failed} could not answer, so only one answer is shown.`;
        }
        showAnswer();
      },
      error: () =>
        this.showAssistantError(
          `Sorry, neither ${asked.map(modelLabel).join(' nor ')} could answer. Try again in a moment, or pick a single model.`,
        ),
    });
  }

  private showAssistantError(text: string): void {
    this.messages.update((list) => [...list, { text, role: 'assistant' }]);
    this.loadingModels.set([]);
  }

  selectModel(model: string): void {
    this.selectedModel.set(model);
    // Keep the menu open for the council, so its two models can be picked straight away.
    if (model !== COUNCIL_ID) {
      this.modelSelectorOpen = false;
    }
  }

  toggleSidebar(): void {
    this.sidebarOpen = !this.sidebarOpen;
  }
}
