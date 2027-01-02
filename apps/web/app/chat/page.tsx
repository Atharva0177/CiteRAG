"use client";

/**
 * P6-T03: the chat page (FR-UI-2/3/5, D-F07/D-F08/D-F09). One conversation
 * per selected collection; asking streams `POST /chat` through the typed SSE
 * client. Truthfulness rules encoded here:
 * - the original question stays visible for the whole turn;
 * - mid-stream, only the stage status line renders — answer content appears
 *   exclusively from the terminal `answer` event (never token streaming);
 * - refusal / failure / stream-ended / disconnect / cancel each render an
 *   honest notice, with retry where retrying is meaningful;
 * - cancel aborts the request and is reported as a cancel, not a failure.
 */

import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { HistoryList } from "@/components/chat/history-list";
import { MessageList, type ChatTurn } from "@/components/chat/message-list";
import { PdfViewer } from "@/components/pdf/viewer";
import { QuestionBox } from "@/components/chat/question-box";
import { ScopeControls } from "@/components/chat/scope-controls";
import { createClient } from "@/lib/api";
import { loadConfig } from "@/lib/config";
import { streamChat } from "@/lib/sse";
import type { StatusStage } from "@/lib/sse";
import type { CitationResolution, Collection, DocumentSummary, Message } from "@/lib/types";

export default function ChatPage() {
  const config = useMemo(() => loadConfig(process.env), []);
  const client = useMemo(() => createClient({ baseUrl: config.apiBaseUrl }), [config]);

  const [collections, setCollections] = useState<Collection[]>([]);
  const [collectionId, setCollectionId] = useState<number | null>(null);
  const [documents, setDocuments] = useState<DocumentSummary[]>([]);
  const [checkedDocIds, setCheckedDocIds] = useState<number[]>([]);
  const [conversationId, setConversationId] = useState<number | null>(null);
  const [history, setHistory] = useState<Message[]>([]);
  const [scopeError, setScopeError] = useState<string | null>(null);
  const [turns, setTurns] = useState<ChatTurn[]>([]);
  const abortRef = useRef<AbortController | null>(null);
  const turnSeq = useRef(0);
  // P6-T05: the citation currently open in the pdf.js viewer, if any.
  const [openCitation, setOpenCitation] = useState<CitationResolution | null>(null);

  const pending = turns.some((turn) => turn.phase === "pending");

  useEffect(() => {
    let active = true;
    void client
      .listCollections()
      .then((list) => {
        if (!active) return;
        setCollections(list);
        setCollectionId((current) => current ?? list[0]?.id ?? null);
      })
      .catch(() => {
        if (active) setScopeError("Could not load collections.");
      });
    return () => {
      active = false;
    };
  }, [client]);

  // Collection switch: fresh conversation, history, documents, and scope.
  useEffect(() => {
    if (collectionId === null) return;
    let active = true;
    setTurns([]);
    setCheckedDocIds([]);
    setHistory([]);
    setDocuments([]);
    setConversationId(null);
    void (async () => {
      try {
        const conversation = await client.createConversation(collectionId);
        const [messages, docs] = await Promise.all([
          client.listMessages(conversation.id),
          client.listDocuments(collectionId),
        ]);
        if (!active) return;
        setConversationId(conversation.id);
        setHistory(messages);
        setDocuments(docs);
        setScopeError(null);
      } catch (err) {
        if (active) {
          setScopeError(
            err instanceof Error ? err.message : "Could not open the conversation.",
          );
        }
      }
    })();
    return () => {
      active = false;
    };
  }, [collectionId, client]);

  const handleAsk = useCallback(
    async (question: string) => {
      if (conversationId === null || collectionId === null || pending) return;
      const controller = new AbortController();
      abortRef.current = controller;
      const id = (turnSeq.current += 1);
      setTurns((current) => [
        ...current,
        {
          id,
          question,
          phase: "pending",
          completed: [],
          stage: null,
          cancelled: false,
          result: null,
        },
      ]);
      const result = await streamChat({
        baseUrl: config.apiBaseUrl,
        body: {
          collection_id: collectionId,
          conversation_id: conversationId,
          question,
          // Nothing checked = whole collection (doc_ids null).
          doc_ids: checkedDocIds.length > 0 ? [...checkedDocIds] : null,
        },
        signal: controller.signal,
        onEvent: (event) => {
          if (event.kind !== "stage") return;
          const stage: StatusStage = event.stage;
          setTurns((current) =>
            current.map((turn) =>
              turn.id === id
                ? {
                    ...turn,
                    stage,
                    completed: turn.completed.includes(stage)
                      ? turn.completed
                      : [...turn.completed, stage],
                  }
                : turn,
            ),
          );
        },
      });
      setTurns((current) =>
        current.map((turn) => (turn.id === id ? { ...turn, phase: "settled", result } : turn)),
      );
      if (abortRef.current === controller) abortRef.current = null;
    },
    [checkedDocIds, collectionId, config.apiBaseUrl, conversationId, pending],
  );

  const handleCancel = useCallback(() => {
    abortRef.current?.abort();
    setTurns((current) =>
      current.map((turn) => (turn.phase === "pending" ? { ...turn, cancelled: true } : turn)),
    );
  }, []);

  const handleToggleDocument = useCallback((documentId: number) => {
    setCheckedDocIds((current) =>
      current.includes(documentId)
        ? current.filter((id) => id !== documentId)
        : [...current, documentId],
    );
  }, []);

  // P6-T05: opening a citation streams its document into the viewer. A
  // citation without a document_id has no file to show — stay honest and
  // keep the chip selection instead of opening an empty viewer.
  const handleOpenCitation = useCallback((citation: CitationResolution) => {
    setOpenCitation(citation.document_id === null ? null : citation);
  }, []);

  const viewer = useMemo(() => {
    if (openCitation === null || openCitation.document_id === null) return null;
    const blocks = openCitation.blocks ?? [];
    const targetPage = openCitation.page_number ?? blocks[0]?.page_no ?? 1;
    const targetBlock =
      blocks.find((block) => block.page_no === targetPage) ?? blocks[0] ?? null;
    return {
      documentId: openCitation.document_id,
      pageNo: targetPage,
      blocks,
      highlightBlockId: targetBlock?.block_id ?? null,
      quote: openCitation.quote,
      fileUrl: client.documentFileUrl(openCitation.document_id),
    };
  }, [client, openCitation]);

  return (
    <>
      <h1>Chat</h1>
      <ScopeControls
        collections={collections}
        selectedCollectionId={collectionId}
        documents={documents}
        checkedDocIds={checkedDocIds}
        onSelectCollection={setCollectionId}
        onToggleDocument={handleToggleDocument}
      />
      {scopeError !== null && (
        <p role="alert" data-testid="scope-error">
          {scopeError}
        </p>
      )}
      <QuestionBox
        pending={pending}
        ready={conversationId !== null && collectionId !== null}
        onSubmit={(q) => void handleAsk(q)}
        onCancel={handleCancel}
      />
      <HistoryList messages={history} />
      <MessageList
        turns={turns}
        onRetry={(q) => void handleAsk(q)}
        onOpenCitation={handleOpenCitation}
      />
      {viewer !== null && (
        <PdfViewer
          key={viewer.documentId}
          documentId={viewer.documentId}
          pageNo={viewer.pageNo}
          blocks={viewer.blocks}
          highlightBlockId={viewer.highlightBlockId}
          quote={viewer.quote}
          fileUrl={viewer.fileUrl}
          onClose={() => setOpenCitation(null)}
        />
      )}
    </>
  );
}