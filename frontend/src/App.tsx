import React, { useEffect, useState } from "react";
import {
  Button,
  Card,
  Form,
  Input,
  Layout,
  Menu,
  Space,
  Tabs,
  Tag,
  Typography,
  message,
} from "antd";
import {
  DashboardOutlined,
  CloudDownloadOutlined,
  ClusterOutlined,
  DeploymentUnitOutlined,
  SwapOutlined,
  SettingOutlined,
  LogoutOutlined,
} from "@ant-design/icons";
import { apiRequest, getStoredToken, setStoredToken } from "./api/client";
import { User } from "./types";
import { DashboardPage } from "./pages/DashboardPage";
import { SubscriptionsPage } from "./pages/SubscriptionsPage";
import { NodesPage } from "./pages/NodesPage";
import { ConverterPage } from "./pages/ConverterPage";
import { SystemPage } from "./pages/SystemPage";
import { XrayPage } from "./pages/XrayPage";

const { Header, Sider, Content } = Layout;

export const App: React.FC = () => {
  const [user, setUser] = useState<User | null>(null);
  const [authChecked, setAuthChecked] = useState(false);
  const [activeKey, setActiveKey] = useState("dashboard");
  const [loginForm] = Form.useForm();
  const [regForm] = Form.useForm();

  useEffect(() => {
    const token = getStoredToken();
    if (!token) {
      setAuthChecked(true);
      return;
    }
    apiRequest<User>("/users/me")
      .then(setUser)
      .catch(() => setStoredToken(null))
      .finally(() => setAuthChecked(true));
  }, []);

  const handleLogin = async () => {
    const values = await loginForm.validateFields();
    try {
      const res = await apiRequest<{ access_token: string; user: User }>("/auth/login", {
        method: "POST",
        body: JSON.stringify(values),
      });
      setStoredToken(res.access_token);
      setUser(res.user);
      message.success("登录成功");
    } catch (err: any) {
      message.error(err.message);
    }
  };

  const handleRegister = async () => {
    const values = await regForm.validateFields();
    try {
      await apiRequest("/auth/register", {
        method: "POST",
        body: JSON.stringify(values),
      });
      message.success("注册成功，请登录");
      regForm.resetFields();
    } catch (err: any) {
      message.error(err.message);
    }
  };

  const handleLogout = async () => {
    try {
      await apiRequest("/auth/logout", { method: "POST" });
    } catch {
      // ignore
    }
    setStoredToken(null);
    setUser(null);
  };

  if (!authChecked) {
    return null;
  }

  if (!user) {
    return (
      <div
        style={{
          minHeight: "100vh",
          display: "flex",
          alignItems: "center",
          justifyContent: "center",
          background: "#f0f2f5",
          padding: 16,
        }}
      >
        <Card style={{ width: 400 }} title="MySub Manager 网络代理订阅管理器">
          <Tabs
            items={[
              {
                key: "login",
                label: "用户登录",
                children: (
                  <Form form={loginForm} layout="vertical" onFinish={handleLogin}>
                    <Form.Item name="username" label="用户名" rules={[{ required: true }]}>
                      <Input placeholder="默认管理员：admin" />
                    </Form.Item>
                    <Form.Item name="password" label="密码" rules={[{ required: true }]}>
                      <Input.Password placeholder="默认密码见 .env 配置" />
                    </Form.Item>
                    <Button type="primary" htmlType="submit" block>
                      登录
                    </Button>
                  </Form>
                ),
              },
              {
                key: "register",
                label: "注册账号",
                children: (
                  <Form form={regForm} layout="vertical" onFinish={handleRegister}>
                    <Form.Item name="username" label="用户名" rules={[{ required: true, min: 3 }]}>
                      <Input />
                    </Form.Item>
                    <Form.Item name="email" label="邮箱">
                      <Input />
                    </Form.Item>
                    <Form.Item name="password" label="密码" rules={[{ required: true, min: 6 }]}>
                      <Input.Password />
                    </Form.Item>
                    <Button type="primary" htmlType="submit" block>
                      注册
                    </Button>
                  </Form>
                ),
              },
            ]}
          />
        </Card>
      </div>
    );
  }

  const readonlyMode = user.role === "readonly";

  return (
    <Layout style={{ minHeight: "100vh" }}>
      <Sider breakpoint="lg" collapsedWidth="0">
        <div
          style={{
            height: 56,
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            color: "#fff",
            fontWeight: 600,
            fontSize: 16,
          }}
        >
          MySub Manager
        </div>
        <Menu
          theme="dark"
          mode="inline"
          selectedKeys={[activeKey]}
          onClick={(e) => setActiveKey(e.key)}
          items={[
            { key: "dashboard", icon: <DashboardOutlined />, label: "首页概览" },
            { key: "subscriptions", icon: <CloudDownloadOutlined />, label: "订阅管理" },
            { key: "xray", icon: <DeploymentUnitOutlined />, label: "Xray 入站与客户端" },
            { key: "nodes", icon: <ClusterOutlined />, label: "节点与分组" },
            { key: "converter", icon: <SwapOutlined />, label: "配置转换" },
            { key: "system", icon: <SettingOutlined />, label: "系统设置" },
          ]}
        />
      </Sider>
      <Layout>
        <Header
          style={{
            background: "#fff",
            padding: "0 20px",
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            borderBottom: "1px solid #f0f0f0",
          }}
        >
          <Typography.Text strong>网络代理订阅统一管理平台</Typography.Text>
          <Space>
            <Tag color="blue">{user.username}</Tag>
            <Tag>{user.role}</Tag>
            <Button size="small" icon={<LogoutOutlined />} onClick={handleLogout}>
              退出
            </Button>
          </Space>
        </Header>
        <Content style={{ margin: 16 }}>
          {activeKey === "dashboard" && <DashboardPage />}
          {activeKey === "subscriptions" && <SubscriptionsPage readonlyMode={readonlyMode} />}
          {activeKey === "xray" && <XrayPage readonlyMode={readonlyMode} />}
          {activeKey === "nodes" && <NodesPage readonlyMode={readonlyMode} />}
          {activeKey === "converter" && <ConverterPage />}
          {activeKey === "system" && <SystemPage currentUser={user} />}
        </Content>
      </Layout>
    </Layout>
  );
};

export default App;
