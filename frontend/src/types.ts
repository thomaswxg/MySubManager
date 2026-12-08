export type UserRole = "admin" | "user" | "readonly";

export interface User {
  id: number;
  username: string;
  email?: string | null;
  role: UserRole;
  is_active: boolean;
  created_at: string;
  updated_at: string;
}

export interface SubscriptionUsage {
  id?: number | null;
  subscription_id: number;
  upload_bytes?: number | null;
  download_bytes?: number | null;
  total_bytes?: number | null;
  remaining_bytes?: number | null;
  expire_at?: string | null;
  source: string;
  has_data: boolean;
  display_text: string;
  recorded_at?: string | null;
}

export interface Subscription {
  id: number;
  user_id: number;
  name: string;
  url_masked: string;
  status: "pending" | "updating" | "success" | "failed" | "expired";
  update_interval: number;
  auto_update: boolean;
  enabled: boolean;
  node_count: number;
  last_error?: string | null;
  last_updated_at?: string | null;
  next_update_at?: string | null;
  retry_count: number;
  created_at: string;
  updated_at: string;
  usage?: SubscriptionUsage | null;
}

export interface ProxyNode {
  id: number;
  subscription_id: number;
  subscription_name?: string | null;
  user_id: number;
  name: string;
  server: string;
  port: number;
  protocol: string;
  region: string;
  enabled: boolean;
  latency?: number | null;
  status: "untested" | "available" | "unavailable" | "timeout";
  last_error?: string | null;
  last_tested_at?: string | null;
  group_ids: number[];
  created_at: string;
  updated_at: string;
}

export interface NodeGroup {
  id: number;
  user_id: number;
  name: string;
  description?: string | null;
  node_count: number;
  created_at: string;
  updated_at: string;
}

export interface UpdateTask {
  id: number;
  subscription_id: number;
  subscription_name?: string | null;
  trigger_type: string;
  status: string;
  detected_format?: string | null;
  nodes_total: number;
  nodes_added: number;
  nodes_updated: number;
  error_message?: string | null;
  started_at: string;
  finished_at?: string | null;
}

export interface OperationLog {
  id: number;
  user_id?: number | null;
  username?: string | null;
  action: string;
  resource_type: string;
  resource_id?: string | null;
  status: string;
  detail?: string | null;
  ip_address?: string | null;
  created_at: string;
}

export interface XrayInbound {
  id: number;
  user_id: number;
  name: string;
  protocol: string;
  server: string;
  port: number;
  network: string;
  security: string;
  server_name?: string | null;
  path?: string | null;
  grpc_service_name?: string | null;
  reality_public_key?: string | null;
  reality_short_id?: string | null;
  flow?: string | null;
  fingerprint?: string | null;
  enabled: boolean;
  remark?: string | null;
  clients_total: number;
  clients_active: number;
  upload_bytes: number;
  download_bytes: number;
  traffic_used_bytes: number;
  status: string;
  created_at: string;
  updated_at: string;
}

export interface XrayClient {
  id: number;
  inbound_id: number;
  inbound_name: string;
  user_id: number;
  name: string;
  enabled: boolean;
  traffic_limit_bytes?: number | null;
  upload_bytes: number;
  download_bytes: number;
  traffic_used_bytes: number;
  traffic_remaining_bytes?: number | null;
  traffic_percent?: number | null;
  expires_at?: string | null;
  ip_limit: number;
  status: string;
  online: boolean;
  last_seen_at?: string | null;
  last_ip?: string | null;
  last_subscription_at?: string | null;
  token_prefix: string;
  sub_path: string;
  share_link: string;
  created_at: string;
  updated_at: string;
}

export interface DashboardStats {
  subscriptions_total: number;
  subscriptions_failed: number;
  nodes_total: number;
  nodes_available: number;
  nodes_unavailable: number;
  nodes_untested: number;
  groups_total: number;
  xray_inbounds_total: number;
  xray_clients_total: number;
  xray_clients_active: number;
  xray_clients_online: number;
  xray_traffic_used_bytes: number;
  recent_tasks: UpdateTask[];
  expiring_subscriptions: {
    subscription_id: number;
    subscription_name: string;
    expire_at: string;
    expired: boolean;
  }[];
  usage_summaries: (SubscriptionUsage & { subscription_name: string })[];
}
