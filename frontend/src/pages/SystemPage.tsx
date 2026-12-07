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
  Table,
  Tabs,
  Tag,
  message,
} from "antd";
import { apiRequest, getStoredToken } from "../api/client";
import { OperationLog, User } from "../types";

interface Props {
  currentUser: User;
}

export const SystemPage: React.FC<Props> = ({ currentUser }) => {
  const [users, setUsers] = useState<User[]>([]);
  const [logs, setLogs] = useState<OperationLog[]>([]);
  const [schedulerStatus, setSchedulerStatus] = useState<Record<string, unknown> | null>(null);
  const [userModalOpen, setUserModalOpen] = useState(false);
  const [pwdForm] = Form.useForm();
  const [userForm] = Form.useForm();

  const isAdmin = currentUser.role === "admin";

  const loadData = useCallback(async () => {
    try {
      const logList = await apiRequest<OperationLog[]>("/logs?limit=100");
      setLogs(logList);
      if (isAdmin) {
        const [uList, sched] = await Promise.all([
          apiRequest<User[]>("/users"),
          apiRequest<Record<string, unknown>>("/system/scheduler"),
        ]);
        setUsers(uList);
        setSchedulerStatus(sched);
      }
    } catch (err: any) {
      message.error(err.message);
    }
  }, [isAdmin]);

  useEffect(() => {
    loadData();
  }, [loadData]);

  const handlePasswordChange = async () => {
    const vals = await pwdForm.validateFields();
    try {
      await apiRequest("/users/me/password", {
        method: "PUT",
        body: JSON.stringify(vals),
      });
      message.success("密码已修改");
      pwdForm.resetFields();
    } catch (err: any) {
      message.error(err.message);
    }
  };

  const handleCreateUser = async () => {
    const vals = await userForm.validateFields();
    try {
      await apiRequest("/users", {
        method: "POST",
        body: JSON.stringify(vals),
      });
      message.success("用户已创建");
      setUserModalOpen(false);
      userForm.resetFields();
      loadData();
    } catch (err: any) {
      message.error(err.message);
    }
  };

  const handleDeleteUser = async (uid: number) => {
    try {
      await apiRequest(`/users/${uid}`, { method: "DELETE" });
      message.success("用户已删除");
      loadData();
    } catch (err: any) {
      message.error(err.message);
    }
  };

  const triggerScheduler = async () => {
    try {
      const res = await apiRequest<{ updated_subscriptions: number }>("/system/scheduler/run", {
        method: "POST",
      });
      message.success(`已触发到期订阅更新：${res.updated_subscriptions} 个`);
      loadData();
    } catch (err: any) {
      message.error(err.message);
    }
  };

  const downloadBackup = async () => {
    const token = getStoredToken();
    const resp = await fetch("/api/v1/system/backup", {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    });
    if (!resp.ok) {
      message.error("备份导出失败");
      return;
    }
    const blob = await resp.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "mysub-backup.json";
    a.click();
    URL.revokeObjectURL(url);
  };

  const tabItems = [
    {
      key: "logs",
      label: "操作日志",
      children: (
        <Table
          rowKey="id"
          size="small"
          dataSource={logs}
          columns={[
            { title: "用户", dataIndex: "username", key: "username", width: 110 },
            { title: "动作", dataIndex: "action", key: "action", width: 160 },
            { title: "资源", dataIndex: "resource_type", key: "resource_type", width: 110 },
            {
              title: "状态",
              dataIndex: "status",
              key: "status",
              width: 90,
              render: (s: string) => <Tag color={s === "success" ? "green" : "red"}>{s}</Tag>,
            },
            { title: "详情（已脱敏）", dataIndex: "detail", key: "detail", ellipsis: true },
            {
              title: "时间",
              dataIndex: "created_at",
              key: "created_at",
              width: 180,
              render: (v: string) => new Date(v).toLocaleString(),
            },
          ]}
        />
      ),
    },
    {
      key: "account",
      label: "个人安全",
      children: (
        <Card title="修改登录密码" size="small" style={{ maxWidth: 420 }}>
          <Form form={pwdForm} layout="vertical" onFinish={handlePasswordChange}>
            <Form.Item name="current_password" label="当前密码" rules={[{ required: true }]}>
              <Input.Password />
            </Form.Item>
            <Form.Item name="new_password" label="新密码" rules={[{ required: true, min: 6 }]}>
              <Input.Password />
            </Form.Item>
            <Button type="primary" htmlType="submit" disabled={currentUser.role === "readonly"}>
              更新密码
            </Button>
          </Form>
        </Card>
      ),
    },
  ];

  if (isAdmin) {
    tabItems.unshift({
      key: "users",
      label: "用户管理",
      children: (
        <div>
          <Space style={{ marginBottom: 12 }}>
            <Button type="primary" onClick={() => setUserModalOpen(true)}>创建用户</Button>
          </Space>
          <Table
            rowKey="id"
            dataSource={users}
            columns={[
              { title: "用户名", dataIndex: "username", key: "username" },
              { title: "邮箱", dataIndex: "email", key: "email" },
              { title: "角色", dataIndex: "role", key: "role", render: (r: string) => <Tag>{r}</Tag> },
              {
                title: "状态",
                dataIndex: "is_active",
                key: "is_active",
                render: (a: boolean) => <Tag color={a ? "green" : "red"}>{a ? "正常" : "禁用"}</Tag>,
              },
              {
                title: "操作",
                key: "actions",
                render: (_: unknown, u: User) => (
                  <Popconfirm
                    title={`确定删除用户 ${u.username}？`}
                    onConfirm={() => handleDeleteUser(u.id)}
                    disabled={u.id === currentUser.id}
                  >
                    <Button size="small" danger disabled={u.id === currentUser.id}>删除</Button>
                  </Popconfirm>
                ),
              },
            ]}
          />
        </div>
      ),
    });
    tabItems.push({
      key: "ops",
      label: "定时任务与备份",
      children: (
        <Space direction="vertical" style={{ width: "100%" }}>
          <Card title="自动更新调度器" size="small">
            <pre style={{ margin: 0 }}>{JSON.stringify(schedulerStatus, null, 2)}</pre>
            <Button type="primary" style={{ marginTop: 12 }} onClick={triggerScheduler}>
              立即检查并执行到期更新
            </Button>
          </Card>
          <Card title="数据备份" size="small">
            <Button onClick={downloadBackup}>导出系统备份快照 (JSON)</Button>
          </Card>
        </Space>
      ),
    });
  }

  return (
    <Card title="系统与用户设置">
      <Tabs items={tabItems} />

      <Modal
        title="创建新用户"
        open={userModalOpen}
        onOk={handleCreateUser}
        onCancel={() => setUserModalOpen(false)}
      >
        <Form form={userForm} layout="vertical">
          <Form.Item name="username" label="用户名" rules={[{ required: true }]}>
            <Input />
          </Form.Item>
          <Form.Item name="password" label="密码" rules={[{ required: true, min: 6 }]}>
            <Input.Password />
          </Form.Item>
          <Form.Item name="email" label="邮箱">
            <Input />
          </Form.Item>
          <Form.Item name="role" label="角色" initialValue="user">
            <Select
              options={[
                { label: "普通用户 (user)", value: "user" },
                { label: "只读用户 (readonly)", value: "readonly" },
                { label: "超级管理员 (admin)", value: "admin" },
              ]}
            />
          </Form.Item>
        </Form>
      </Modal>
    </Card>
  );
};
