import React, { useCallback, useEffect, useState } from "react";
import {
  Button,
  Card,
  Drawer,
  Form,
  Input,
  InputNumber,
  Modal,
  Popconfirm,
  Progress,
  Select,
  Space,
  Switch,
  Table,
  Tag,
  Typography,
  message,
} from "antd";
import {
  ApiOutlined,
  CopyOutlined,
  DeleteOutlined,
  EditOutlined,
  KeyOutlined,
  PlusOutlined,
  ReloadOutlined,
  TeamOutlined,
} from "@ant-design/icons";
import { apiRequest } from "../api/client";
import { XrayClient, XrayInbound } from "../types";

interface Props {
  readonlyMode: boolean;
}

const GB = 1024 * 1024 * 1024;

const inboundColors: Record<string, string> = {
  active: "green",
  empty: "default",
  suspended: "orange",
  disabled: "red",
};

const clientColors: Record<string, string> = {
  active: "green",
  disabled: "default",
  expired: "red",
  quota_exceeded: "orange",
  inbound_disabled: "red",
};

const inboundLabels: Record<string, string> = {
  active: "运行中",
  empty: "无客户端",
  suspended: "全部停用",
  disabled: "入站停用",
};

const clientLabels: Record<string, string> = {
  active: "正常",
  disabled: "已停用",
  expired: "已到期",
  quota_exceeded: "流量用尽",
  inbound_disabled: "入站停用",
};

function formatBytes(value?: number | null): string {
  if (value == null) return "不限";
  let size = Number(value);
  const units = ["B", "KB", "MB", "GB", "TB", "PB"];
  let unit = 0;
  while (size >= 1024 && unit < units.length - 1) {
    size /= 1024;
    unit += 1;
  }
  return `${size.toFixed(unit === 0 ? 0 : 2)} ${units[unit]}`;
}

function toDateTimeInput(value?: string | null): string | undefined {
  if (!value) return undefined;
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return undefined;
  const offset = date.getTimezoneOffset() * 60_000;
  return new Date(date.getTime() - offset).toISOString().slice(0, 16);
}

async function copyText(value: string, label: string) {
  try {
    await navigator.clipboard.writeText(value);
    message.success(`${label}已复制`);
  } catch {
    message.error("复制失败，请手动复制");
  }
}

export const XrayPage: React.FC<Props> = ({ readonlyMode }) => {
  const [inbounds, setInbounds] = useState<XrayInbound[]>([]);
  const [clients, setClients] = useState<XrayClient[]>([]);
  const [loading, setLoading] = useState(false);
  const [clientsLoading, setClientsLoading] = useState(false);
  const [selectedInbound, setSelectedInbound] = useState<XrayInbound | null>(null);
  const [clientDrawerOpen, setClientDrawerOpen] = useState(false);
  const [inboundModalOpen, setInboundModalOpen] = useState(false);
  const [clientModalOpen, setClientModalOpen] = useState(false);
  const [editingInbound, setEditingInbound] = useState<XrayInbound | null>(null);
  const [editingClient, setEditingClient] = useState<XrayClient | null>(null);
  const [inboundForm] = Form.useForm();
  const [clientForm] = Form.useForm();

  const loadInbounds = useCallback(async () => {
    setLoading(true);
    try {
      const rows = await apiRequest<XrayInbound[]>("/xray/inbounds");
      setInbounds(rows);
      return rows;
    } catch (error: any) {
      message.error(error.message);
      return [];
    } finally {
      setLoading(false);
    }
  }, []);

  const loadClients = useCallback(async (inbound: XrayInbound) => {
    setClientsLoading(true);
    try {
      const rows = await apiRequest<XrayClient[]>(`/xray/inbounds/${inbound.id}/clients`);
      setClients(rows);
      return rows;
    } catch (error: any) {
      message.error(error.message);
      return [];
    } finally {
      setClientsLoading(false);
    }
  }, []);

  useEffect(() => {
    loadInbounds();
  }, [loadInbounds]);

  const openCreateInbound = () => {
    setEditingInbound(null);
    inboundForm.resetFields();
    inboundForm.setFieldsValue({
      protocol: "vless",
      network: "tcp",
      security: "none",
      enabled: true,
      fingerprint: "chrome",
    });
    setInboundModalOpen(true);
  };

  const openEditInbound = (inbound: XrayInbound) => {
    setEditingInbound(inbound);
    inboundForm.setFieldsValue(inbound);
    setInboundModalOpen(true);
  };

  const saveInbound = async () => {
    const values = await inboundForm.validateFields();
    try {
      if (editingInbound) {
        await apiRequest(`/xray/inbounds/${editingInbound.id}`, {
          method: "PUT",
          body: JSON.stringify(values),
        });
        message.success("Xray 入站已更新");
      } else {
        await apiRequest("/xray/inbounds", {
          method: "POST",
          body: JSON.stringify(values),
        });
        message.success("Xray 入站已创建");
      }
      setInboundModalOpen(false);
      await loadInbounds();
      if (selectedInbound && editingInbound?.id === selectedInbound.id) {
        setSelectedInbound({ ...selectedInbound, ...values });
      }
    } catch (error: any) {
      message.error(error.message);
    }
  };

  const deleteInbound = async (inbound: XrayInbound) => {
    try {
      await apiRequest(`/xray/inbounds/${inbound.id}`, { method: "DELETE" });
      message.success("Xray 入站及其客户端已删除");
      if (selectedInbound?.id === inbound.id) {
        setClientDrawerOpen(false);
        setSelectedInbound(null);
      }
      await loadInbounds();
    } catch (error: any) {
      message.error(error.message);
    }
  };

  const openClients = async (inbound: XrayInbound) => {
    setSelectedInbound(inbound);
    setClientDrawerOpen(true);
    await loadClients(inbound);
  };

  const openCreateClient = () => {
    if (!selectedInbound) return;
    setEditingClient(null);
    clientForm.resetFields();
    clientForm.setFieldsValue({ enabled: true, ip_limit: 0 });
    setClientModalOpen(true);
  };

  const openEditClient = (client: XrayClient) => {
    setEditingClient(client);
    clientForm.setFieldsValue({
      name: client.name,
      enabled: client.enabled,
      traffic_limit_gb:
        client.traffic_limit_bytes == null
          ? undefined
          : Number((client.traffic_limit_bytes / GB).toFixed(4)),
      expires_at: toDateTimeInput(client.expires_at),
      ip_limit: client.ip_limit,
    });
    setClientModalOpen(true);
  };

  const saveClient = async () => {
    if (!selectedInbound) return;
    const values = await clientForm.validateFields();
    const payload = {
      name: values.name,
      enabled: values.enabled,
      ip_limit: values.ip_limit || 0,
      traffic_limit_bytes:
        values.traffic_limit_gb == null || values.traffic_limit_gb === 0
          ? null
          : Math.round(values.traffic_limit_gb * GB),
      expires_at: values.expires_at
        ? new Date(values.expires_at).toISOString()
        : null,
    };
    try {
      if (editingClient) {
        await apiRequest(`/xray/clients/${editingClient.id}`, {
          method: "PUT",
          body: JSON.stringify(payload),
        });
        message.success("客户端已更新");
      } else {
        await apiRequest(`/xray/inbounds/${selectedInbound.id}/clients`, {
          method: "POST",
          body: JSON.stringify(payload),
        });
        message.success("客户端已创建，分享链接与订阅链接已生成");
      }
      setClientModalOpen(false);
      const [, freshInbounds] = await Promise.all([loadClients(selectedInbound), loadInbounds()]);
      const nextInbound = freshInbounds.find((item) => item.id === selectedInbound.id);
      if (nextInbound) setSelectedInbound(nextInbound);
    } catch (error: any) {
      message.error(error.message);
    }
  };

  const deleteClient = async (client: XrayClient) => {
    try {
      await apiRequest(`/xray/clients/${client.id}`, { method: "DELETE" });
      message.success("客户端已删除");
      if (selectedInbound) {
        const [, freshInbounds] = await Promise.all([loadClients(selectedInbound), loadInbounds()]);
        const nextInbound = freshInbounds.find((item) => item.id === selectedInbound.id);
        if (nextInbound) setSelectedInbound(nextInbound);
      }
    } catch (error: any) {
      message.error(error.message);
    }
  };

  const resetTraffic = async (client: XrayClient) => {
    try {
      await apiRequest(`/xray/clients/${client.id}/reset-traffic`, { method: "POST" });
      message.success("流量计数已重置");
      if (selectedInbound) {
        const [, freshInbounds] = await Promise.all([loadClients(selectedInbound), loadInbounds()]);
        const nextInbound = freshInbounds.find((item) => item.id === selectedInbound.id);
        if (nextInbound) setSelectedInbound(nextInbound);
      }
    } catch (error: any) {
      message.error(error.message);
    }
  };

  const rotateClient = async (client: XrayClient) => {
    try {
      await apiRequest(`/xray/clients/${client.id}/rotate`, {
        method: "POST",
        body: JSON.stringify({}),
      });
      message.success("凭据与订阅 token 已轮换，旧链接立即失效");
      if (selectedInbound) await loadClients(selectedInbound);
    } catch (error: any) {
      message.error(error.message);
    }
  };

  const inboundColumns = [
    {
      title: "入站",
      key: "name",
      render: (_: unknown, inbound: XrayInbound) => (
        <Space direction="vertical" size={0}>
          <Typography.Text strong>{inbound.name}</Typography.Text>
          <Typography.Text type="secondary">
            {inbound.server}:{inbound.port}
          </Typography.Text>
        </Space>
      ),
    },
    {
      title: "协议 / 传输",
      key: "protocol",
      width: 150,
      render: (_: unknown, inbound: XrayInbound) => (
        <Space size={4} wrap>
          <Tag color="blue">{inbound.protocol.toUpperCase()}</Tag>
          <Tag>{inbound.network.toUpperCase()}</Tag>
          <Tag color={inbound.security === "none" ? "default" : "purple"}>
            {inbound.security.toUpperCase()}
          </Tag>
        </Space>
      ),
    },
    {
      title: "客户端",
      key: "clients",
      width: 115,
      render: (_: unknown, inbound: XrayInbound) =>
        `${inbound.clients_active} / ${inbound.clients_total}`,
    },
    {
      title: "累计流量",
      key: "traffic",
      width: 130,
      render: (_: unknown, inbound: XrayInbound) => formatBytes(inbound.traffic_used_bytes),
    },
    {
      title: "状态",
      dataIndex: "status",
      key: "status",
      width: 110,
      render: (value: string) => (
        <Tag color={inboundColors[value] || "default"}>{inboundLabels[value] || value}</Tag>
      ),
    },
    {
      title: "操作",
      key: "actions",
      width: 290,
      render: (_: unknown, inbound: XrayInbound) => (
        <Space size="small" wrap>
          <Button size="small" icon={<TeamOutlined />} onClick={() => openClients(inbound)}>
            客户端
          </Button>
          <Button
            size="small"
            icon={<EditOutlined />}
            disabled={readonlyMode}
            onClick={() => openEditInbound(inbound)}
          />
          <Popconfirm
            title="删除入站会同时删除全部客户端和订阅 token，确定继续？"
            onConfirm={() => deleteInbound(inbound)}
            disabled={readonlyMode}
          >
            <Button size="small" danger icon={<DeleteOutlined />} disabled={readonlyMode} />
          </Popconfirm>
        </Space>
      ),
    },
  ];

  const clientColumns = [
    {
      title: "客户端",
      key: "name",
      render: (_: unknown, client: XrayClient) => (
        <Space direction="vertical" size={0}>
          <Space size={6}>
            <span
              style={{
                width: 8,
                height: 8,
                borderRadius: "50%",
                display: "inline-block",
                background: client.online ? "#52c41a" : "#bfbfbf",
              }}
            />
            <Typography.Text strong>{client.name}</Typography.Text>
          </Space>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            {client.online ? `在线 ${client.last_ip || ""}` : "离线"}
          </Typography.Text>
        </Space>
      ),
    },
    {
      title: "流量",
      key: "traffic",
      width: 240,
      render: (_: unknown, client: XrayClient) => (
        <div>
          <div style={{ display: "flex", justifyContent: "space-between", gap: 8 }}>
            <Typography.Text>{formatBytes(client.traffic_used_bytes)}</Typography.Text>
            <Typography.Text type="secondary">
              / {formatBytes(client.traffic_limit_bytes)}
            </Typography.Text>
          </div>
          {client.traffic_limit_bytes != null && (
            <Progress
              percent={Math.min(100, Math.round(client.traffic_percent || 0))}
              size="small"
              status={
                client.status === "quota_exceeded"
                  ? "exception"
                  : client.traffic_percent && client.traffic_percent > 80
                  ? "active"
                  : "normal"
              }
            />
          )}
        </div>
      ),
    },
    {
      title: "到期",
      dataIndex: "expires_at",
      key: "expires_at",
      width: 120,
      render: (value: string | null) =>
        value ? new Date(value).toLocaleDateString() : "永不过期",
    },
    {
      title: "IP 限制",
      dataIndex: "ip_limit",
      key: "ip_limit",
      width: 90,
      render: (value: number) => (value ? value : "不限"),
    },
    {
      title: "状态",
      dataIndex: "status",
      key: "status",
      width: 105,
      render: (value: string) => (
        <Tag color={clientColors[value] || "default"}>{clientLabels[value] || value}</Tag>
      ),
    },
    {
      title: "操作",
      key: "actions",
      width: 330,
      render: (_: unknown, client: XrayClient) => (
        <Space size={[4, 4]} wrap>
          <Button
            size="small"
            icon={<ApiOutlined />}
            onClick={() => copyText(client.share_link, "分享链接")}
          >
            分享
          </Button>
          <Button
            size="small"
            icon={<CopyOutlined />}
            onClick={() =>
              copyText(`${window.location.origin}${client.sub_path}`, "订阅链接")
            }
          >
            订阅
          </Button>
          <Popconfirm
            title="重置该客户端的已用流量？"
            onConfirm={() => resetTraffic(client)}
            disabled={readonlyMode}
          >
            <Button size="small" icon={<ReloadOutlined />} disabled={readonlyMode} />
          </Popconfirm>
          <Popconfirm
            title="轮换后旧凭据和旧订阅链接会立即失效，确定继续？"
            onConfirm={() => rotateClient(client)}
            disabled={readonlyMode}
          >
            <Button size="small" icon={<KeyOutlined />} disabled={readonlyMode} />
          </Popconfirm>
          <Button
            size="small"
            icon={<EditOutlined />}
            disabled={readonlyMode}
            onClick={() => openEditClient(client)}
          />
          <Popconfirm
            title="确定删除该客户端？"
            onConfirm={() => deleteClient(client)}
            disabled={readonlyMode}
          >
            <Button size="small" danger icon={<DeleteOutlined />} disabled={readonlyMode} />
          </Popconfirm>
        </Space>
      ),
    },
  ];

  const totalClients = inbounds.reduce((sum, item) => sum + item.clients_total, 0);
  const activeClients = inbounds.reduce((sum, item) => sum + item.clients_active, 0);
  const totalTraffic = inbounds.reduce((sum, item) => sum + item.traffic_used_bytes, 0);

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <Card title="Xray 入站与客户端">
        <Space wrap style={{ marginBottom: 16 }}>
          <Tag color="blue">入站 {inbounds.length}</Tag>
          <Tag color="green">活跃客户端 {activeClients}</Tag>
          <Tag>客户端总数 {totalClients}</Tag>
          <Tag color="purple">累计流量 {formatBytes(totalTraffic)}</Tag>
          <Button icon={<ReloadOutlined />} onClick={loadInbounds}>
            刷新
          </Button>
          {!readonlyMode && (
            <Button type="primary" icon={<PlusOutlined />} onClick={openCreateInbound}>
              新建入站
            </Button>
          )}
        </Space>
        <Table
          rowKey="id"
          loading={loading}
          dataSource={inbounds}
          columns={inboundColumns}
          scroll={{ x: 900 }}
          locale={{ emptyText: "暂无 Xray 入站，请先创建入站。" }}
        />
      </Card>

      <Drawer
        title={
          selectedInbound
            ? `${selectedInbound.name} · 客户端管理`
            : "客户端管理"
        }
        width="min(1180px, 96vw)"
        open={clientDrawerOpen}
        onClose={() => {
          setClientDrawerOpen(false);
          setSelectedInbound(null);
          setClients([]);
        }}
        extra={
          !readonlyMode ? (
            <Button type="primary" icon={<PlusOutlined />} onClick={openCreateClient}>
              新建客户端
            </Button>
          ) : null
        }
      >
        {selectedInbound && (
          <Space wrap style={{ marginBottom: 16 }}>
            <Tag color="blue">{selectedInbound.protocol.toUpperCase()}</Tag>
            <Tag>{selectedInbound.server}:{selectedInbound.port}</Tag>
            <Tag>{selectedInbound.network.toUpperCase()}</Tag>
            <Tag color="purple">{selectedInbound.security.toUpperCase()}</Tag>
          </Space>
        )}
        <Table
          rowKey="id"
          size="small"
          loading={clientsLoading}
          dataSource={clients}
          columns={clientColumns}
          scroll={{ x: 1000 }}
          locale={{ emptyText: "尚未创建客户端。" }}
        />
      </Drawer>

      <Modal
        title={editingInbound ? "编辑 Xray 入站" : "新建 Xray 入站"}
        open={inboundModalOpen}
        onOk={saveInbound}
        onCancel={() => setInboundModalOpen(false)}
        width={680}
        destroyOnClose
      >
        <Form form={inboundForm} layout="vertical">
          <Space style={{ display: "flex" }} align="start">
            <Form.Item
              name="name"
              label="入站名称"
              rules={[{ required: true, message: "请输入入站名称" }]}
              style={{ flex: 1 }}
            >
              <Input placeholder="例如：香港 VLESS Reality" />
            </Form.Item>
            <Form.Item
              name="protocol"
              label="协议"
              rules={[{ required: true }]}
              style={{ width: 160 }}
            >
              <Select
                options={["vless", "vmess", "trojan", "ss", "socks5"].map((value) => ({
                  label: value.toUpperCase(),
                  value,
                }))}
              />
            </Form.Item>
          </Space>
          <Space style={{ display: "flex" }} align="start">
            <Form.Item
              name="server"
              label="服务器 / 域名"
              rules={[{ required: true, message: "请输入服务器地址" }]}
              style={{ flex: 1 }}
            >
              <Input placeholder="edge.example.com" />
            </Form.Item>
            <Form.Item
              name="port"
              label="端口"
              rules={[{ required: true }]}
              style={{ width: 130 }}
            >
              <InputNumber min={1} max={65535} style={{ width: "100%" }} />
            </Form.Item>
            <Form.Item name="enabled" label="启用" valuePropName="checked" style={{ width: 80 }}>
              <Switch />
            </Form.Item>
          </Space>
          <Space style={{ display: "flex" }} align="start">
            <Form.Item name="network" label="传输" style={{ width: 160 }}>
              <Select
                options={[
                  { label: "TCP / Raw", value: "tcp" },
                  { label: "WebSocket", value: "ws" },
                  { label: "gRPC", value: "grpc" },
                ]}
              />
            </Form.Item>
            <Form.Item name="security" label="安全层" style={{ width: 160 }}>
              <Select
                options={[
                  { label: "无", value: "none" },
                  { label: "TLS", value: "tls" },
                  { label: "REALITY", value: "reality" },
                ]}
              />
            </Form.Item>
            <Form.Item name="server_name" label="SNI / Server Name" style={{ flex: 1 }}>
              <Input placeholder="cdn.example.com" />
            </Form.Item>
          </Space>
          <Space style={{ display: "flex" }} align="start">
            <Form.Item name="path" label="WebSocket Path" style={{ flex: 1 }}>
              <Input placeholder="/ws" />
            </Form.Item>
            <Form.Item name="grpc_service_name" label="gRPC Service" style={{ flex: 1 }}>
              <Input placeholder="grpc-service" />
            </Form.Item>
            <Form.Item name="flow" label="VLESS Flow" style={{ width: 190 }}>
              <Select
                allowClear
                options={[
                  { label: "xtls-rprx-vision", value: "xtls-rprx-vision" },
                ]}
              />
            </Form.Item>
          </Space>
          <Space style={{ display: "flex" }} align="start">
            <Form.Item name="reality_public_key" label="REALITY Public Key" style={{ flex: 1 }}>
              <Input placeholder="创建 REALITY 入站时填写" />
            </Form.Item>
            <Form.Item name="reality_short_id" label="REALITY Short ID" style={{ width: 220 }}>
              <Input />
            </Form.Item>
            <Form.Item name="fingerprint" label="uTLS" style={{ width: 130 }}>
              <Input placeholder="chrome" />
            </Form.Item>
          </Space>
          <Form.Item name="remark" label="备注">
            <Input.TextArea rows={2} placeholder="线路、用途或上游节点说明" />
          </Form.Item>
        </Form>
      </Modal>

      <Modal
        title={editingClient ? "编辑 Xray 客户端" : "新建 Xray 客户端"}
        open={clientModalOpen}
        onOk={saveClient}
        onCancel={() => setClientModalOpen(false)}
        destroyOnClose
      >
        <Form form={clientForm} layout="vertical">
          <Form.Item
            name="name"
            label="客户端名称"
            rules={[{ required: true, message: "请输入客户端名称" }]}
          >
            <Input placeholder="例如：Alice iPhone" />
          </Form.Item>
          <Space style={{ display: "flex" }} align="start">
            <Form.Item
              name="traffic_limit_gb"
              label="流量配额 (GB，留空不限)"
              style={{ flex: 1 }}
            >
              <InputNumber min={0.1} precision={2} style={{ width: "100%" }} />
            </Form.Item>
            <Form.Item
              name="ip_limit"
              label="同时在线 IP 限制"
              style={{ width: 190 }}
            >
              <InputNumber min={0} max={10000} style={{ width: "100%" }} />
            </Form.Item>
          </Space>
          <Form.Item name="expires_at" label="到期时间（留空永久有效）">
            <Input type="datetime-local" />
          </Form.Item>
          <Form.Item name="enabled" label="启用客户端" valuePropName="checked">
            <Switch />
          </Form.Item>
          {!editingClient && (
            <Typography.Paragraph type="secondary">
              系统会自动生成协议凭据、分享链接和独立订阅 token。IP 限制字段作为策略元数据保存；实际封禁需要 Xray 节点侧策略执行。
            </Typography.Paragraph>
          )}
        </Form>
      </Modal>
    </div>
  );
};
