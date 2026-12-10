"use client";

import Link from "next/link";
import { useId, useState, type FormEvent } from "react";
import { fr } from "@/i18n/fr";
import { sendReplyRequest, type Receipt, type ReplyCapacity } from "@/lib/paroles";
import {
  addressId,
  EMAIL_MAX_CHARS,
  focusControl,
  NAME_MAX_CHARS,
  NoScript,
  NoTarget,
  Receipted,
  refusal,
  useAddressQuery,
} from "@/components/intake";
import { button, control, link, muted } from "@/components/styles";

// The longest reply the API stores unless its server says otherwise (PAROLES_REPLY_MAX_CHARS);
// the API has the last word.
const TEXT_MAX_CHARS = 5000;
// Every capacity of the contract has its label: a missing one fails the build.
const LABELS: Record<ReplyCapacity, string> = fr.reply.capacities;
const CAPACITIES = Object.keys(LABELS) as ReplyCapacity[];

type Field = "name" | "capacity" | "email" | "text" | null;

function Request({ statementId }: { statementId: string }) {
  const id = useId();
  const [name, setName] = useState("");
  const [capacity, setCapacity] = useState<ReplyCapacity | null>(null);
  const [email, setEmail] = useState("");
  const [text, setText] = useState("");
  const [sending, setSending] = useState(false);
  const [receipt, setReceipt] = useState<Receipt | null>(null);
  const [error, setError] = useState<{ field: Field; message: string } | null>(null);

  function missing(): { field: Field; message: string } | null {
    if (name.trim() === "") return { field: "name", message: fr.reply.errors.name };
    if (capacity === null) return { field: "capacity", message: fr.reply.errors.capacity };
    if (email.trim() === "") return { field: "email", message: fr.reply.errors.email };
    const length = text.trim().length;
    if (length === 0 || length > TEXT_MAX_CHARS) {
      return { field: "text", message: fr.reply.errors.text(TEXT_MAX_CHARS) };
    }
    return null;
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (sending) return;
    const refused = missing();
    if (refused !== null || capacity === null) {
      setError(refused);
      // The control the refusal is about takes the keyboard (the first choice, for the capacity).
      if (refused !== null && refused.field !== null) {
        focusControl(
          refused.field === "capacity"
            ? `${id}-capacity-${CAPACITIES[0]}`
            : `${id}-${refused.field}`,
        );
      }
      return;
    }
    setSending(true);
    setError(null);
    try {
      setReceipt(
        await sendReplyRequest({
          statement_id: statementId,
          requester_name: name.trim(),
          requester_capacity: capacity,
          requester_email: email.trim(),
          text: text.trim(),
        }),
      );
    } catch (caught) {
      setError({ field: null, message: refusal(caught, fr.reply.errors) });
    } finally {
      setSending(false);
    }
  }

  if (receipt !== null) {
    return (
      <Receipted
        receipt={receipt}
        sent={fr.reply.sent}
        acknowledgment={receipt.acknowledged ? fr.reply.acknowledged : fr.reply.acknowledgedLater}
      />
    );
  }
  const errorId = `${id}-error`;
  const invalid = (field: Field) => error?.field === field || undefined;
  const describes = (field: Field, hintId?: string) =>
    [hintId, error?.field === field ? errorId : undefined].filter(Boolean).join(" ") || undefined;
  return (
    <form onSubmit={submit} noValidate className="flex flex-col gap-6">
      <p>
        {fr.reply.target}{" "}
        <Link href={`/parole/${statementId}`} className={link}>
          {fr.reply.targetLink}
        </Link>
      </p>
      <p className={muted}>{fr.reply.required}</p>
      <div className="flex flex-col gap-1">
        <label htmlFor={`${id}-name`} className="font-medium">
          {fr.reply.nameLabel}
        </label>
        <input
          id={`${id}-name`}
          type="text"
          className={control}
          autoComplete="name"
          maxLength={NAME_MAX_CHARS}
          required
          aria-describedby={describes("name")}
          aria-invalid={invalid("name")}
          value={name}
          onChange={(event) => setName(event.target.value)}
        />
      </div>
      <div
        role="radiogroup"
        aria-labelledby={`${id}-capacity`}
        aria-describedby={describes("capacity")}
        aria-required="true"
        className="flex flex-col gap-1"
      >
        <p id={`${id}-capacity`} className="font-medium">
          {fr.reply.capacityLegend}
        </p>
        {CAPACITIES.map((item) => (
          <label key={item} className="flex items-center gap-2">
            <input
              id={`${id}-capacity-${item}`}
              type="radio"
              name={`${id}-capacity`}
              value={item}
              checked={capacity === item}
              onChange={() => setCapacity(item)}
            />
            {LABELS[item]}
          </label>
        ))}
      </div>
      <div className="flex flex-col gap-1">
        <label htmlFor={`${id}-email`} className="font-medium">
          {fr.reply.emailLabel}
        </label>
        <p id={`${id}-email-hint`} className={muted}>
          {fr.reply.emailHint}
        </p>
        <input
          id={`${id}-email`}
          type="email"
          className={control}
          autoComplete="email"
          maxLength={EMAIL_MAX_CHARS}
          required
          aria-describedby={describes("email", `${id}-email-hint`)}
          aria-invalid={invalid("email")}
          value={email}
          onChange={(event) => setEmail(event.target.value)}
        />
      </div>
      <div className="flex flex-col gap-1">
        <label htmlFor={`${id}-text`} className="font-medium">
          {fr.reply.textLabel}
        </label>
        <p id={`${id}-text-hint`} className={muted}>
          {fr.reply.textHint(TEXT_MAX_CHARS)}
        </p>
        <textarea
          id={`${id}-text`}
          className={control}
          rows={8}
          maxLength={TEXT_MAX_CHARS}
          required
          aria-describedby={describes("text", `${id}-text-hint`)}
          aria-invalid={invalid("text")}
          value={text}
          onChange={(event) => setText(event.target.value)}
        />
      </div>
      {error !== null && (
        <p id={errorId} role="alert" className="font-medium">
          {error.message}
        </p>
      )}
      <div>
        <button type="submit" className={button} aria-disabled={sending}>
          {sending ? fr.reply.sending : fr.reply.submit}
        </button>
      </div>
    </form>
  );
}

/**
 * "Droit de réponse": the person a statement is attributed to, or who acts for them, asks to
 * reply to it. The statement is named by the address of the page (`?parole=<id>`). Nothing is
 * published before a moderator checked who asks.
 */
export function ReplyForm() {
  const query = useAddressQuery();
  // On the server the address is not known yet: the form waits for the browser to read it.
  if (query === null) return <NoScript />;
  const statementId = addressId(query, "parole");
  // One request per statement: Next keeps this page, hidden, when the reader leaves it, and
  // shows it again for another address. Neither a receipt nor a draft follows to the next one.
  if (statementId !== null) return <Request key={statementId} statementId={statementId} />;
  return <NoTarget text={fr.reply.noTarget} start={fr.reply.start} />;
}
