export interface CollabUser {
  id: string;
  name: string;
  color: string;
  role?: CollabRole;
  workflowId?: string;
  sessionId?: string;
  avatar?: string;
}

export type CollabRole = 'owner' | 'editor' | 'viewer' | 'commenter';

export interface LivePresenceUser {
  session_id: string;
  user_id: string;
  name: string;
  color: string;
  role: CollabRole;
  workflow_id: string;
}

export interface AuthUser {
  id: string;
  name: string;
  color: string;
  kind?: 'guest' | 'account';
}

export interface AwarenessState {
  user: CollabUser;
  cursor: { x: number; y: number; visible: boolean; worldX?: number; worldY?: number } | null;
  selection: {
    nodeIds: string[];
    box?: { x: number; y: number; w: number; h: number } | null;
  };
  viewport?: { x: number; y: number; scale: number };
  timestamp: number;
}

export interface Comment {
  id: string;
  workflow_id: string;
  node_id: string | null;
  user_id: string;
  user_name: string;
  user_color: string;
  content: string;
  parent_id: string | null;
  resolved: boolean;
  created_at: string;
  updated_at: string;
  replies: Comment[];
}

export interface WorkflowVersion {
  id: string;
  workflow_id: string;
  user_id: string;
  user_name: string;
  name: string | null;
  auto_save: boolean;
  node_count: number;
  edge_count: number;
  created_at: string;
}

export interface WorkflowTemplate {
  id: string;
  workflow_id: string;
  user_id: string;
  title: string;
  description: string;
  tags: string;
  is_public: boolean;
  fork_count: number;
  created_at: string;
}

export interface AuditEntry {
  id: string;
  workflow_id: string;
  user_id: string;
  user_name: string;
  action: string;
  target_type: string;
  target_id: string;
  payload: Record<string, unknown>;
  performed_at: string;
}

interface VersionDiffSummary {
  id: string;
  name: string | null;
  created_at?: string;
}

export interface VersionDiffResult {
  version_a?: VersionDiffSummary;
  version_b?: VersionDiffSummary;
  nodes: {
    added: string[];
    removed: string[];
    modified?: string[];
    common?: string[];
  };
  edges: {
    added: string[];
    removed: string[];
    modified?: string[];
    common?: string[];
  };
  groups?: {
    added: string[];
    removed: string[];
    modified?: string[];
    common?: string[];
  };
  meta_changes: Record<string, { before: unknown; after: unknown }>;
}
