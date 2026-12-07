import React, { useCallback, useEffect, useState } from "react";
import {
  Button,
  Card,
  Form,
  Input,
  Modal,
  Popconfirm,
  Select,
  Space,
  Switch,
  Table,
  Tag,
  message,
} from "antd";
import { ThunderboltOutlined, PlusOutlined, DeleteOutlined } from "@ant-design/icons";
import { apiRequest } from "../api/client";
import { NodeGroup, ProxyNode, Subscription } from "../types";

interface Props {
  readonlyMode: boolean;
}

export const NodesPage: React.FC<Props> = ({ readonlyMode }) => {
  const [nodes, setNodes] = useState<ProxyNode[]>([]);
  const [total, setTotal] = useState(0);
  const [subs, setSubs] = useState<Subscription[]>([]);
  const [groups, setGroups] = useState<NodeGroup[]>([]);
  const [loading, setLoading] = useState(false);
  const [testingBatch, setTestingBatch] = useState(false);
  const [selectedRowKeys, setSelectedRowKeys] = useState<React.Key[]>([]);

  const [search, setSearch] = useState("");
  const [subFilter, setSubFilter] = useState<number | undefined>();
  const [groupFilter, setGroupFilter] = useState<number | undefined>();
  const [protocolFilter, setProtocolFilter] = useState<string | undefined>();
  const [statusFilter, setStatusFilter] = useState<string | undefined>();
  const [sortBy, setSortBy] = useState<string>("id");
  const [page, setPage] = useState(1);

  const [groupModalOpen, setGroupModalOpen] = useState(false);
  const [targetGroupId, setTargetGroupId] = useState<number | undefined>();
  const [groupForm] = Form.useForm();

  const loadMeta = useCallback(async () => {
    const [subList, grpList] = await Promise.all([
      apiRequest<Subscription[]>("/subscriptions"),
      apiRequest<NodeGroup[]>("/groups"),
    ]);
    setSubs(subList);
    setGroups(grpList);
  }, []);

  const loadNodes = useCallback(async () => {
    setLoading(true);
    try {
      const qs = new URLSearchParams();
      qs.set("page", String(page));
      qs.set("page_size", "25");
      qs.set("sort_by", sortBy);
      qs.set("sort_order", "asc");
      if (search.trim()) qs.set("search", search.trim());
      if (subFilter) qs.set("subscription_id", String(subFilter));
      if (groupFilter) qs.set("group_id", String(groupFilter));
      if (protocolFilter) qs.set("protocol", protocolFilter);
      if (statusFilter) qs.set("status", statusFilter);

      const res = await apiRequest<{ items: ProxyNode[]; total: number }>(`/nodes?${qs.toString()}`);
      setNodes(res.items);
      setTotal(res.total);
    } catch (err: any) {
      message.error(err.message);
    } finally {
      setLoading(false);
    }
  }, [page, sortBy, search, subFilter, groupFilter, protocolFilter, statusFilter]);

  useEffect(() => {
    loadMeta();
  }, [loadMeta]);

  useEffect(() => {
    loadNodes();
  }, [loadNodes]);

  const toggleEnabled = async (node: ProxyNode, checked: boolean) => {
    try {
      await apiRequest(`/nodes/${node.id}`, {
        method: "PUT",
        body: JSON.stringify({ enabled: checked }),
      });
      loadNodes();
    } catch (err: any) {
      message.error(err.message);
    }
  };

  const testSingle = async (node: ProxyNode) => {
    try {
      const res = await apiRequest<{ status: string; latency?: number; error_message?: string }>(
        `/nodes/${node.id}/test`,
        { method: "POST", body: JSON.stringify({ mode: "auto" }) }
      );
      if (res.status === "available") {
        message.success(`${node.name}: ${res.latency} ms`);
      } else {
        message.warning(`${node.name}: ${res.status} (${res.error_message || ""})`);
      }
      loadNodes();
    } catch (err: any) {
      message.error(err.message);
    }
  };

  const runBatchTest = async () => {
    if (selectedRowKeys.length === 0) return;
    setTestingBatch(true);
    try {
      await apiRequest("/nodes/test-batch", {
        method: "POST",
        body: JSON.stringify({ node_ids: selectedRowKeys, mode: "auto" }),
      });
      message.success(`已完成 ${selectedRowKeys.length} 个节点测速`);
      loadNodes();
    } catch (err: any) {
      message.error(err.message);
    } finally {
      setTestingBatch(false);
    }
  };

  const runBatchAction = async (action: "enable" | "disable" | "delete" | "add_to_group") => {
    if (selectedRowKeys.length === 0) return;
    try {
      await apiRequest("/nodes/batch", {
        method: "POST",
        body: JSON.stringify({
          node_ids: selectedRowKeys,
          action,
          group_id: action === "add_to_group" ? targetGroupId : undefined,
        }),
      });
      message.success("批量操作完成");
      setSelectedRowKeys([]);
      loadNodes();
      loadMeta();
    } catch (err: any) {
      message.error(err.message);
    }
  };

  const createGroup = async () => {
    const vals = await groupForm.validateFields();
    try {
      await apiRequest("/groups", { method: "POST", body: JSON.stringify(vals) });
      message.success("分组已创建");
      setGroupModalOpen(false);
      groupForm.resetFields();
      loadMeta();
    } catch (err: any) {
      message.error(err.message);
    }
  };

  const deleteGroup = async (gid: number) => {
    try {
      await apiRequest(`/groups/${gid}`, { method: "DELETE" });
      if (groupFilter === gid) setGroupFilter(undefined);
      message.success("分组已删除");
      loadMeta();
      loadNodes();
    } catch (err: any) {
      message.error(err.message);
    }
  };

  const columns = [
    { title: "节点名称", dataIndex: "name", key: "name", ellipsis: true },
    { title: "协议", dataIndex: "protocol", key: "protocol", width: 85, render: (p: string) => <Tag>{p.toUpperCase()}</Tag> },
    { title: "地区", dataIndex: "region", key: "region", width: 80 },
    { title: "服务器", dataIndex: "server", key: "server", ellipsis: true },
    { title: "端口", dataIndex: "port", key: "port", width: 75 },
    {
      title: "延迟",
      dataIndex: "latency",
      key: "latency",
      width: 95,
      render: (lat: number | null | undefined, r: ProxyNode) => {
        if (r.status === "available" && lat != null) {
          return <Tag color={lat < 150 ? "green" : "gold"}>{lat} ms</Tag>;
        }
        if (r.status === "untested") return <Tag>未测速</Tag>;
        return <Tag color="red">{r.status}</Tag>;
      },
    },
    {
      title: "启用",
      dataIndex: "enabled",
      key: "enabled",
      width: 75,
      render: (val: boolean, r: ProxyNode) => (
        <Switch size="small" checked={val} disabled={readonlyMode} onChange={(c) => toggleEnabled(r, c)} />
      ),
    },
    {
      title: "操作",
      key: "actions",
      width: 100,
      render: (_: unknown, r: ProxyNode) => (
        <Button
          size="small"
          icon={<ThunderboltOutlined />}
          disabled={readonlyMode}
          onClick={() => testSingle(r)}
        >
          测速
        </Button>
      ),
    },
  ];

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <Card
        title="节点分组"
        size="small"
        extra={
          !readonlyMode && (
            <Button size="small" icon={<PlusOutlined />} onClick={() => setGroupModalOpen(true)}>
              新建分组
            </Button>
          )
        }
      >
        <Space wrap>
          <Tag
            color={!groupFilter ? "blue" : "default"}
            style={{ cursor: "pointer" }}
            onClick={() => { setGroupFilter(undefined); setPage(1); }}
          >
            全部分组
          </Tag>
          {groups.map((g) => (
            <Tag
              key={g.id}
              color={groupFilter === g.id ? "blue" : "default"}
              closable={!readonlyMode}
              onClose={(e) => {
                e.preventDefault();
                deleteGroup(g.id);
              }}
              style={{ cursor: "pointer" }}
              onClick={() => { setGroupFilter(g.id); setPage(1); }}
            >
              {g.name} ({g.node_count})
            </Tag>
          ))}
        </Space>
      </Card>

      <Card title="节点管理">
        <Space wrap style={{ marginBottom: 16 }}>
          <Input.Search
            placeholder="搜索节点名/地址/地区"
            allowClear
            style={{ width: 220 }}
            onSearch={(v) => { setSearch(v); setPage(1); }}
          />
          <Select
            allowClear
            placeholder="筛选订阅"
            style={{ width: 160 }}
            value={subFilter}
            onChange={(v) => { setSubFilter(v); setPage(1); }}
            options={subs.map((s) => ({ label: s.name, value: s.id }))}
          />
          <Select
            allowClear
            placeholder="协议"
            style={{ width: 120 }}
            value={protocolFilter}
            onChange={(v) => { setProtocolFilter(v); setPage(1); }}
            options={["vmess", "vless", "trojan", "ss", "socks5"].map((p) => ({ label: p.toUpperCase(), value: p }))}
          />
          <Select
            allowClear
            placeholder="状态"
            style={{ width: 120 }}
            value={statusFilter}
            onChange={(v) => { setStatusFilter(v); setPage(1); }}
            options={[
              { label: "可用", value: "available" },
              { label: "不可用", value: "unavailable" },
              { label: "超时", value: "timeout" },
              { label: "未测速", value: "untested" },
            ]}
          />
          <Select
            value={sortBy}
            style={{ width: 130 }}
            onChange={(v) => setSortBy(v)}
            options={[
              { label: "默认排序", value: "id" },
              { label: "按延迟升序", value: "latency" },
              { label: "按名称排序", value: "name" },
            ]}
          />
        </Space>

        {!readonlyMode && selectedRowKeys.length > 0 && (
          <Space wrap style={{ marginBottom: 12 }}>
            <Button type="primary" loading={testingBatch} onClick={runBatchTest}>
              批量测速 ({selectedRowKeys.length})
            </Button>
            <Button onClick={() => runBatchAction("enable")}>批量启用</Button>
            <Button onClick={() => runBatchAction("disable")}>批量禁用</Button>
            <Select
              placeholder="选择分组"
              style={{ width: 140 }}
              value={targetGroupId}
              onChange={setTargetGroupId}
              options={groups.map((g) => ({ label: g.name, value: g.id }))}
            />
            <Button disabled={!targetGroupId} onClick={() => runBatchAction("add_to_group")}>
              加入分组
            </Button>
            <Popconfirm title="确定删除选中节点？" onConfirm={() => runBatchAction("delete")}>
              <Button danger icon={<DeleteOutlined />}>批量删除</Button>
            </Popconfirm>
          </Space>
        )}

        <Table
          rowKey="id"
          loading={loading}
          dataSource={nodes}
          columns={columns}
          scroll={{ x: 850 }}
          rowSelection={
            readonlyMode
              ? undefined
              : {
                  selectedRowKeys,
                  onChange: setSelectedRowKeys,
                }
          }
          pagination={{
            current: page,
            pageSize: 25,
            total,
            onChange: setPage,
          }}
        />
      </Card>

      <Modal
        title="新建节点分组"
        open={groupModalOpen}
        onOk={createGroup}
        onCancel={() => setGroupModalOpen(false)}
      >
        <Form form={groupForm} layout="vertical">
          <Form.Item name="name" label="分组名称" rules={[{ required: true, message: "请输入分组名称" }]}>
            <Input placeholder="例如：日本节点" />
          </Form.Item>
          <Form.Item name="description" label="描述">
            <Input placeholder="可选描述" />
          </Form.Item>
        </Form>
      </Modal>
    </div>
  );
};
