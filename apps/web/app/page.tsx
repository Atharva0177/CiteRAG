import Link from "next/link";

export default function HomePage() {
  return (
    <>
      <h1>CiteRAG</h1>
      <p>
        Grounded question answering over your own documents, with every claim
        verified against cited sources.
      </p>
      <ul>
        <li>
          <Link href="/library">Library</Link> — upload documents, watch
          ingestion progress, manage collections.
        </li>
        <li>
          <Link href="/chat">Chat</Link> — ask questions, follow the live
          verification status, read the verified answer.
        </li>
      </ul>
    </>
  );
}