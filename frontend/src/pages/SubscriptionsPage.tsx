import React, { useCallback, useEffect, useState } from "react";
import {
  Button,
  Card,
  Form,
  Input,
  InputNumber,
  Modal,
  Popconfirm,
  Space,
  Switch,
  Table,
  Tabs,
  Tag,
  message,
} from "antd";
import { PlusOutlined, ReloadOutlined, DeleteOutlined, EditOutlined } from "@ant-design/icons";
import { apiRequest } from "../api/client";
import { Subscription, UpdateTask } from "../types";

interface Props {
  readonlyMode: boolean;
}

export const SubscriptionsPage: React.FC<Props> = ({ readonlyMode }) => {
  const [subs, setSubs] = useState<Subscription[]>([]);
  const [tasks, setTasks] = useState<UpdateTask[]>([]);
  const [loading, setLoading] = useState(false);
  const [refreshingId, setRefreshingId] = useState<number | null>(null);
  const [modalOpen, setModalOpen] = useState(false);
  const [editing, setEditing] = useState<Subscription | null>(null);
  const [form] = Form.useForm();

  const loadData = useCallback(async () => {
    setLoading(true);
    try {
      const [subList, taskList] = await Promise.all([
        apiRequest<Subscription[]>("/subscriptions"),
        apiRequest<UpdateTask[]>("/tasks?limit=50"),
      ]);
      setSubs(subList);
      setTasks(taskList);
    } catch (err: any) {
      message.error(err.message);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadData();
  }, [loadData]);

  const openCreate = () => {
    setEditing(null);
    form.resetFields();
    form.setFieldsValue({ update_interval: 1440, auto_update: true, enabled: true });
    setModalOpen(true);
  };

  const openEdit = (sub: Subscription) => {
    setEditing(sub);
    form.setFieldsValue({
      name: sub.name,
      url: "",
      update_interval: sub.update_interval,
      auto_update: sub.auto_update,
      enabled: sub.enabled,
    });
    setModalOpen(true);
  };

  const handleSave = async () => {
    const values = await form.validateFields();
    try {
      if (editing) {
        const body: Record<string, unknown> = {
          name: values.name,
          update_interval: values.update_interval,
          auto_update: values.auto_update,
          enabled: values.enabled,
        };
        if (values.url && values.url.trim()) {
          body.url = values.url.trim();
        }
        await apiRequest(`/subscriptions/${editing.id}`, {
          method: "PUT",
          body: JSON.stringify(body),
        });
        message.success("订阅已更新");
      } else {
        await apiRequest("/subscriptions", {
          method: "POST",
          body: JSON.stringify(values),
        });
        message.success("订阅已添加");
      }
      setModalOpen(false);
      await loadData();
    } catch (err: any) {
      message.error(err.message);
    }
  };

  const handleRefresh = async (sub: Subscription) => {
    setRefreshingId(sub.id);
    try {
      const res = await apiRequest<{ task: UpdateTask; warnings: string[] }>(
        `/subscriptions/${sub.id}/refresh`,
        { method: "POST" }
      );
      if (res.task.status === "success") {
        message.success(`更新成功：共 ${res.task.nodes_total} 个节点`);
      } else {
        message.warning(`更新失败（已保留原有节点）：${res.task.error_message || "未知错误"}`);
      }
      await loadData();
    } catch (err: any) {
      message.error(err.message);
    } finally {
      setRefreshingId(null);
    }
  };

  const handleDelete = async (id: number) => {
    try {
      await apiRequest(`/subscriptions/${id}`, { method: "DELETE" });
      message.success("订阅已删除");
      await loadData();
    } catch (err: any) {
      message.error(err.message);
    }
  };

  const statusTag = (s: string) => {
    const map: Record<string, string> = {
      success: "green",
      failed: "red",
      updating: "blue",
      expired: "orange",
      pending: "default",
    };
    return <Tag color={map[s] || "default"}>{s}</Tag>;
  };

  const columns = [
    { title: "名称", dataIndex: "name", key: "name" },
    { title: "脱敏地址", dataIndex: "url_masked", key: "url_masked", ellipsis: true },
    { title: "节点数", dataIndex: "node_count", key: "node_count", width: 80 },
    { title: "状态", dataIndex: "status", key: "status", render: statusTag, width: 100 },
    {
      title: "流量 / 到期",
      key: "usage",
      render: (_: unknown, r: Subscription) => r.usage?.display_text || "暂无数据",
    },
    {
      title: "最后更新",
      dataIndex: "last_updated_at",
      key: "last_updated_at",
      render: (v: string | null) => (v ? new Date(v).toLocaleString() : "未更新"),
    },
    {
      title: "操作",
      key: "actions",
      render: (_: unknown, r: Subscription) => (
        <Space size="small">
          <Button
            size="small"
            icon={<ReloadOutlined />}
            loading={refreshingId === r.id}
            disabled={readonlyMode}
            onClick={() => handleRefresh(r)}
          >
            更新
          </Button>
          <Button
            size="small"
            icon={<EditOutlined />}
            disabled={readonlyMode}
            onClick={() => openEdit(r)}
          />
          <Popconfirm
            title="确定删除该订阅及其节点吗？"
            onConfirm={() => handleDelete(r.id)}
            disabled={readonlyMode}
          >
            <Button size="small" danger icon={<DeleteOutlined />} disabled={readonlyMode} />
          </Popconfirm>
        </Space>
      ),
    },
  ];

  const taskColumns = [
    { title: "订阅", dataIndex: "subscription_name", key: "subscription_name" },
    { title: "类型", dataIndex: "trigger_type", key: "trigger_type", width: 90 },
    { title: "格式", dataIndex: "detected_format", key: "detected_format" },
    { title: "状态", dataIndex: "status", key: "status", render: statusTag, width: 90 },
    { title: "节点数", dataIndex: "nodes_total", key: "nodes_total", width: 80 },
    { title: "错误信息", dataIndex: "error_message", key: "error_message", ellipsis: true },
    {
      title: "时间",
      dataIndex: "started_at",
      key: "started_at",
      render: (v: string) => new Date(v).toLocaleString(),
    },
  ];

  return (
    <Card
      title="订阅管理"
      extra={
        <Space>
          <Button icon={<ReloadOutlined />} onClick={loadData}>刷新列表</Button>
          {!readonlyMode && (
            <Button type="primary" icon={<PlusOutlined />} onClick={openCreate}>
              添加订阅
            </Button>
          )}
        </Space>
      }
    >
      <Tabs
        items={[
          {
            key: "list",
            label: "订阅列表",
            children: (
              <Table
                rowKey="id"
                loading={loading}
                dataSource={subs}
                columns={columns}
                scroll={{ x: 850 }}
              />
            ),
          },
          {
            key: "tasks",
            label: "更新记录",
            children: (
              <Table
                rowKey="id"
                loading={loading}
                dataSource={tasks}
                columns={taskColumns}
                scroll={{ x: 750 }}
              />
            ),
          },
        ]}
      />

      <Modal
        title={editing ? "编辑订阅" : "添加订阅"}
        open={modalOpen}
        onOk={handleSave}
        onCancel={() => setModalOpen(false)}
        destroyOnClose
      >
        <Form form={form} layout="vertical">
          <Form.Item name="name" label="订阅名称" rules={[{ required: true, message: "请输入订阅名称" }]}>
            <Input placeholder="例如：主力机场订阅" />
          </Form.Item>
          <Form.Item
            name="url"
            label={editing ? "订阅地址（留空则保持不变）" : "订阅地址"}
            rules={editing ? [] : [{ required: true, message: "请输入 HTTPS/HTTP 订阅链接" }]}
          >
            <Input.Password placeholder="https://example.com/sub?token=..." />
          </Form.Item>
          <Form.Item name="update_interval" label="自动更新周期（分钟，0 为关闭）">
            <InputNumber min={0} max={43200} style={{ width: "100%" }} />
          </Form.Item>
          <Form.Item name="auto_update" label="启用定时自动更新" valuePropName="checked">
            <Switch />
          </Form.Item>
          <Form.Item name="enabled" label="启用订阅" valuePropName="checked">
            <Switch />
          </Form.Item>
        </Form>
      </Modal>
    </Card>
  );
};
