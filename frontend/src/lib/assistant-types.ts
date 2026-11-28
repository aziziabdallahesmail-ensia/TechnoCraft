export type ChatMessage = {
  role: "user" | "assistant"
  content: string
}

export type AssistantStatus = {
  available: boolean
  message: string
  languages: string[]
}

export type AssistantEvidence = {
  id: string
  sql: string
  columns: string[]
  rows: (string | number | boolean | null)[][]
  truncated: boolean
}

export type AssistantReply = {
  status: "answered" | "refused" | "clarification" | "no_data"
  language: "en" | "fr" | "dz"
  answer: string
  scope: string
  evidence: AssistantEvidence[]
  freshness: Record<string, string | number | null>
  links: { label: string; href: string }[]
}
