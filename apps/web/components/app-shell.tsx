"use client";

import Link from "next/link";
import type { ReactNode } from "react";

/**
 * P6-T01: accessible base shell — skip link, landmark nav, main region.
 * T02–T06 mount library/chat/viewer inside `children`.
 */
export function AppShell({ children }: { children: ReactNode }) {
  return (
    <>
      <a href="#main" className="skip-link">
        Skip to main content
      </a>
      <header>
        <nav aria-label="Primary">
          <ul>
            <li>
              <Link href="/">Home</Link>
            </li>
            <li>
              <Link href="/library">Library</Link>
            </li>
            <li>
              <Link href="/chat">Chat</Link>
            </li>
          </ul>
        </nav>
      </header>
      <main id="main">{children}</main>
      <footer>
        <p>CiteRAG — grounded answers with verifiable citations.</p>
      </footer>
    </>
  );
}