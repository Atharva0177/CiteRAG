"use client";

/**
 * P6-T02: collection selection + creation. Each collection is a button in an
 * aria-current list; creating is an explicit form (name + confidential
 * checkbox) with server-error surfacing (duplicate names are 409).
 */

import { useState } from "react";

import type { Collection } from "@/lib/types";

export interface CollectionPickerProps {
  collections: Collection[];
  selectedId: number | null;
  onSelect: (collectionId: number) => void;
  onCreate: (name: string, confidential: boolean) => void;
  /** True while a create request is in flight. */
  creating: boolean;
  error: string | null;
}

export function CollectionPicker({
  collections,
  selectedId,
  onSelect,
  onCreate,
  creating,
  error,
}: CollectionPickerProps) {
  const [name, setName] = useState("");
  const [confidential, setConfidential] = useState(false);

  return (
    <section aria-label="Collections" data-testid="collection-picker">
      <h2>Collections</h2>
      {collections.length === 0 ? (
        <p data-testid="collections-empty">No collections yet — create one below.</p>
      ) : (
        <ul className="collection-list" data-testid="collection-list">
          {collections.map((c) => (
            <li key={c.id}>
              <button
                type="button"
                data-testid={`collection-option-${c.id}`}
                aria-current={selectedId === c.id ? "true" : undefined}
                onClick={() => onSelect(c.id)}
              >
                {c.name}
                {c.confidential ? " (confidential)" : ""}
              </button>
            </li>
          ))}
        </ul>
      )}
      <form
        data-testid="collection-create-form"
        onSubmit={(e) => {
          e.preventDefault();
          const trimmed = name.trim();
          if (trimmed.length === 0) return;
          onCreate(trimmed, confidential);
          setName("");
          setConfidential(false);
        }}
      >
        <label htmlFor="collection-name">New collection</label>
        <input
          id="collection-name"
          value={name}
          onChange={(e) => setName(e.target.value)}
          placeholder="collection name"
          maxLength={200}
          required
        />
        <label htmlFor="collection-confidential">
          <input
            id="collection-confidential"
            type="checkbox"
            checked={confidential}
            onChange={(e) => setConfidential(e.target.checked)}
          />
          confidential (local models only)
        </label>
        <button type="submit" data-testid="collection-create" disabled={creating}>
          {creating ? "Creating…" : "Create"}
        </button>
      </form>
      {error !== null && (
        <p role="alert" data-testid="collection-error">
          {error}
        </p>
      )}
    </section>
  );
}