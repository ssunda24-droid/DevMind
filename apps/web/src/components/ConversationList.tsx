import type { ConversationSummary } from "@/lib/api";

type Props = {
  conversations: ConversationSummary[];
  activeId: number | null;
  disabled: boolean;
  onNew: () => void;
  onOpen: (id: number) => void;
  onDelete: (id: number) => void;
};

// The sidebar. It only displays things and reports clicks; Chat decides what
// actually happens.
export default function ConversationList({
  conversations,
  activeId,
  disabled,
  onNew,
  onOpen,
  onDelete,
}: Props) {
  return (
    <aside className="flex flex-col gap-2 md:w-64 md:shrink-0">
      <button
        type="button"
        onClick={onNew}
        disabled={disabled}
        className="rounded-lg border border-zinc-300 px-3 py-2 text-left hover:bg-zinc-100 disabled:opacity-50 dark:border-zinc-700 dark:hover:bg-zinc-800"
      >
        + New chat
      </button>

      <nav aria-label="Saved chats">
        {conversations.length === 0 ? (
          <p className="px-3 py-2 text-sm text-zinc-500">No saved chats yet.</p>
        ) : (
          <ul className="flex flex-col gap-1">
            {conversations.map((conversation) => (
              <li key={conversation.id} className="flex items-center gap-1">
                <button
                  type="button"
                  onClick={() => onOpen(conversation.id)}
                  disabled={disabled}
                  aria-current={conversation.id === activeId ? "page" : undefined}
                  className={`min-w-0 flex-1 truncate rounded-lg px-3 py-2 text-left text-sm disabled:opacity-50 ${
                    conversation.id === activeId
                      ? "bg-zinc-200 font-medium dark:bg-zinc-800"
                      : "hover:bg-zinc-100 dark:hover:bg-zinc-900"
                  }`}
                >
                  {conversation.title}
                </button>
                <button
                  type="button"
                  onClick={() => onDelete(conversation.id)}
                  disabled={disabled}
                  aria-label={`Delete chat: ${conversation.title}`}
                  className="rounded-lg px-2 py-2 text-sm text-zinc-500 hover:bg-zinc-100 hover:text-red-600 disabled:opacity-50 dark:hover:bg-zinc-900"
                >
                  ✕
                </button>
              </li>
            ))}
          </ul>
        )}
      </nav>
    </aside>
  );
}
