import React, { useEffect, useState } from "react";
import { Alert, Card, Col, Progress, Row, Statistic, Table, Tag, Typography } from "antd";
import { apiRequest } from "../api/client";
import { DashboardStats, UpdateTask } from "../types";

const { Title } = Typography;

function formatBytes(value: number): string {
  let size = value || 0;
  const units = ["B", "KB", "MB", "GB", "TB"];
  let unit = 0;
  while (size >= 1024 && unit < units.length - 1) {
    size /= 1024;
    unit += 1;
  }
  return `${size.toFixed(unit === 0 ? 0 : 2)} ${units[unit]}`;
}

export const DashboardPage: React.FC = () => {
  const [stats, setStats] = useState<DashboardStats | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    setLoading(true);
    apiRequest<DashboardStats>("/dashboard/stats")
      .then(setStats)
      .finally(() => setLoading(false));
  }, []);

  const taskColumns = [
    {
      title: "订阅名称",
      dataIndex: "subscription_name",
      key: "subscription_name",
      render: (v: string, r: UpdateTask) => v || `#${r.subscription_id}`,
    },
    {
      title: "触发方式",
      dataIndex: "trigger_type",
      key: "trigger_type",
    },
    {
      title: "识别格式",
      dataIndex: "detected_format",
      key: "detected_format",
      render: (v: string | null) => v || "-",
    },
    {
      title: "状态",
      dataIndex: "status",
      key: "status",
      render: (s: string) => (
        <Tag color={s === "success" ? "green" : s === "failed" ? "red" : "blue"}>{s}</Tag>
      ),
    },
    {
      title: "节点统计",
      key: "nodes",
      render: (_: unknown, r: UpdateTask) => `${r.nodes_total} (+${r.nodes_added})`,
    },
    {
      title: "开始时间",
      dataIndex: "started_at",
      key: "started_at",
      render: (v: string) => new Date(v).toLocaleString(),
    },
  ];

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <Title level={4} style={{ margin: 0 }}>系统概览</Title>

      {stats && stats.expiring_subscriptions.length > 0 && (
        <Alert
          type="warning"
          showIcon
          message={`有 ${stats.expiring_subscriptions.length} 个订阅即将到期或已过期`}
          description={stats.expiring_subscriptions
            .map((e) => `${e.subscription_name} (${new Date(e.expire_at).toLocaleDateString()})`)
            .join("；")}
        />
      )}

      <Row gutter={[16, 16]}>
        <Col xs={12} md={6}>
          <Card loading={loading}>
            <Statistic title="订阅总数" value={stats?.subscriptions_total ?? 0} />
          </Card>
        </Col>
        <Col xs={12} md={6}>
          <Card loading={loading}>
            <Statistic title="节点总数" value={stats?.nodes_total ?? 0} />
          </Card>
        </Col>
        <Col xs={12} md={6}>
          <Card loading={loading}>
            <Statistic
              title="可用节点"
              value={stats?.nodes_available ?? 0}
              valueStyle={{ color: "#3f8600" }}
            />
          </Card>
        </Col>
        <Col xs={12} md={6}>
          <Card loading={loading}>
            <Statistic
              title="不可用 / 超时"
              value={stats?.nodes_unavailable ?? 0}
              valueStyle={{ color: "#cf1322" }}
            />
          </Card>
        </Col>
      </Row>

      <Row gutter={[16, 16]}>
        <Col xs={12} md={6}>
          <Card loading={loading}>
            <Statistic title="Xray 入站" value={stats?.xray_inbounds_total ?? 0} />
          </Card>
        </Col>
        <Col xs={12} md={6}>
          <Card loading={loading}>
            <Statistic title="Xray 客户端" value={stats?.xray_clients_total ?? 0} />
          </Card>
        </Col>
        <Col xs={12} md={6}>
          <Card loading={loading}>
            <Statistic
              title="在线客户端"
              value={stats?.xray_clients_online ?? 0}
              suffix={`/ ${stats?.xray_clients_active ?? 0} 活跃`}
              valueStyle={{ color: "#1677ff" }}
            />
          </Card>
        </Col>
        <Col xs={12} md={6}>
          <Card loading={loading}>
            <Statistic
              title="客户端累计流量"
              value={formatBytes(stats?.xray_traffic_used_bytes ?? 0)}
            />
          </Card>
        </Col>
      </Row>

      <Row gutter={[16, 16]}>
        <Col xs={24} lg={14}>
          <Card title="最近更新记录" size="small">
            <Table
              rowKey="id"
              size="small"
              loading={loading}
              dataSource={stats?.recent_tasks ?? []}
              columns={taskColumns}
              pagination={false}
            />
          </Card>
        </Col>
        <Col xs={24} lg={10}>
          <Card title="订阅流量与到期概览" size="small" loading={loading}>
            <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
              {(stats?.usage_summaries ?? []).length === 0 && (
                <Typography.Text type="secondary">暂无订阅流量数据</Typography.Text>
              )}
              {(stats?.usage_summaries ?? []).map((u) => {
                const used = (u.upload_bytes || 0) + (u.download_bytes || 0);
                const percent =
                  u.total_bytes && u.total_bytes > 0
                    ? Math.min(100, Math.round((used / u.total_bytes) * 100))
                    : 0;
                return (
                  <div key={u.subscription_id}>
                    <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 4 }}>
                      <Typography.Text strong>{u.subscription_name}</Typography.Text>
                      <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                        {u.display_text}
                      </Typography.Text>
                    </div>
                    {u.has_data && u.total_bytes ? <Progress percent={percent} size="small" /> : null}
                  </div>
                );
              })}
            </div>
          </Card>
        </Col>
      </Row>
    </div>
  );
};
