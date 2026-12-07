import React, { useEffect, useState } from "react";
import { Alert, Button, Card, Input, Popconfirm, Select, Space, Switch, Table, Tag, Typography, message } from "antd";
import { DownloadOutlined, SwapOutlined, CopyOutlined } from "@ant-design/icons";
import { apiDownload, apiRequest } from "../api/client";
import { NodeGroup, Subscription } from "../types";

interface SubTokenItem {
  id: number;
  name: string;
  sub_path: string;
  default_client: string;
  created_at: string;
}

export const ConverterPage: React.FC = () => {
  const [targetFormat, setTargetFormat] = useState<"clash" | "singbox" | "uri">("clash");
  const [subscriptionId, setSubscriptionId] = useState<number | undefined>();
  const [groupId, setGroupId] = useState<number | undefined>();
  const [groupName, setGroupName] = useState("Proxy");
  const [includeDisabled, setIncludeDisabled] = useState(false);

  const [subs, setSubs] = useState<Subscription[]>([]);
  const [groups, setGroups] = useState<NodeGroup[]>([]);
  const [subTokens, setSubTokens] = useState<SubTokenItem[]>([]);
  const [tokName, setTokName] = useState("");
  const [tokClient, setTokClient] = useState<"auto" | "clash" | "singbox" | "uri">("auto");
  const [output, setOutput] = useState("");
  const [warnings, setWarnings] = useState<string[]>([]);
  const [loading, setLoading] = useState(false);

  const loadTokens = () => apiRequest<SubTokenItem[]>("/sub-tokens").then(setSubTokens);

  useEffect(() => {
    Promise.all([
      apiRequest<Subscription[]>("/subscriptions"),
      apiRequest<NodeGroup[]>("/groups"),
      apiRequest<SubTokenItem[]>("/sub-tokens"),
    ]).then(([s, g, t]) => {
      setSubs(s);
      setGroups(g);
      setSubTokens(t);
    });
  }, []);

  const buildPayload = () => ({
    target_format: targetFormat,
    subscription_id: subscriptionId,
    group_id: groupId,
    group_name: groupName || "Proxy",
    include_disabled: includeDisabled,
  });

  const handleConvert = async () => {
    setLoading(true);
    try {
      const res = await apiRequest<{ content: string; warnings: string[]; node_count: number }>(
        "/config/convert",
        { method: "POST", body: JSON.stringify(buildPayload()) }
      );
      setOutput(res.content);
      setWarnings(res.warnings);
      message.success(`已生成配置（包含 ${res.node_count} 个节点）`);
    } catch (err: any) {
      message.error(err.message);
    } finally {
      setLoading(false);
    }
  };

  const handleExport = async () => {
    try {
      const filename =
        targetFormat === "clash"
          ? "mysub-clash.yaml"
          : targetFormat === "singbox"
          ? "mysub-singbox.json"
          : "mysub-uri.txt";
      await apiDownload("/config/export", buildPayload(), filename);
      message.success("已开始下载配置文件");
    } catch (err: any) {
      message.error(err.message);
    }
  };

  const handleCopy = async () => {
    if (!output) return;
    await navigator.clipboard.writeText(output);
    message.success("已复制到剪贴板");
  };

  const handleCreateToken = async () => {
    if (!tokName.trim()) return message.warning("请输入分发链接名称");
    try {
      await apiRequest("/sub-tokens", {
        method: "POST",
        body: JSON.stringify({
          name: tokName.trim(),
          subscription_id: subscriptionId,
          group_id: groupId,
          default_client: tokClient,
        }),
      });
      setTokName("");
      message.success("订阅分发链接已生成");
      loadTokens();
    } catch (err: any) {
      message.error(err.message);
    }
  };

  const handleRevokeToken = async (id: number) => {
    await apiRequest(`/sub-tokens/${id}`, { method: "DELETE" });
    message.success("已吊销链接");
    loadTokens();
  };

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <Card title="配置转换与导出">
        <Space wrap style={{ marginBottom: 16 }}>
          <Select
            value={targetFormat}
            style={{ width: 190 }}
            onChange={setTargetFormat}
            options={[
              { label: "Clash / Mihomo YAML", value: "clash" },
              { label: "sing-box JSON", value: "singbox" },
              { label: "V2Ray Base64 (URI)", value: "uri" },
            ]}
          />
          <Select
            allowClear
            placeholder="全部订阅"
            style={{ width: 170 }}
            value={subscriptionId}
            onChange={setSubscriptionId}
            options={subs.map((s) => ({ label: s.name, value: s.id }))}
          />
          <Select
            allowClear
            placeholder="全部分组"
            style={{ width: 170 }}
            value={groupId}
            onChange={setGroupId}
            options={groups.map((g) => ({ label: g.name, value: g.id }))}
          />
          <Input
            style={{ width: 150 }}
            value={groupName}
            onChange={(e) => setGroupName(e.target.value)}
            placeholder="策略组名称"
          />
          <Space>
            <span>包含禁用节点</span>
            <Switch checked={includeDisabled} onChange={setIncludeDisabled} />
          </Space>
          <Button type="primary" icon={<SwapOutlined />} loading={loading} onClick={handleConvert}>
            生成配置
          </Button>
          <Button icon={<DownloadOutlined />} onClick={handleExport}>
            下载文件
          </Button>
          {output && (
            <Button icon={<CopyOutlined />} onClick={handleCopy}>
              复制内容
            </Button>
          )}
        </Space>

        {warnings.length > 0 && (
          <Alert
            type="info"
            showIcon
            style={{ marginBottom: 16 }}
            message={`转换提示 (${warnings.length})`}
            description={warnings.slice(0, 6).join("\n")}
          />
        )}

        {output ? (
          <Input.TextArea
            value={output}
            readOnly
            rows={14}
            style={{ fontFamily: "monospace", fontSize: 12 }}
          />
        ) : (
          <Typography.Text type="secondary">选择目标格式并点击“生成配置”预览 YAML / JSON / Base64 内容。</Typography.Text>
        )}
      </Card>

      <Card title="客户端订阅分发链接（支持 User-Agent 自动识别与 ?client= 覆盖）">
        <Space wrap style={{ marginBottom: 12 }}>
          <Input
            style={{ width: 220 }}
            value={tokName}
            onChange={(e) => setTokName(e.target.value)}
            placeholder="链接名称（如：手机 Clash）"
          />
          <Select
            value={tokClient}
            style={{ width: 180 }}
            onChange={setTokClient}
            options={[
              { label: "按 User-Agent 自动识别", value: "auto" },
              { label: "默认 Clash", value: "clash" },
              { label: "默认 sing-box", value: "singbox" },
              { label: "默认 V2Ray URI", value: "uri" },
            ]}
          />
          <Button type="primary" onClick={handleCreateToken}>生成订阅链接</Button>
        </Space>
        <Table
          rowKey="id"
          size="small"
          dataSource={subTokens}
          pagination={false}
          columns={[
            { title: "名称", dataIndex: "name", key: "name" },
            {
              title: "订阅地址",
              dataIndex: "sub_path",
              key: "sub_path",
              render: (p: string) => <code>{`${window.location.origin}${p}`}</code>,
            },
            { title: "默认格式", dataIndex: "default_client", key: "default_client", render: (c: string) => <Tag>{c}</Tag> },
            {
              title: "操作",
              key: "actions",
              render: (_: unknown, r: SubTokenItem) => (
                <Space>
                  <Button
                    size="small"
                    onClick={() => {
                      navigator.clipboard.writeText(`${window.location.origin}${r.sub_path}`);
                      message.success("已复制订阅链接");
                    }}
                  >
                    复制
                  </Button>
                  <Popconfirm title="确定吊销此订阅链接？" onConfirm={() => handleRevokeToken(r.id)}>
                    <Button size="small" danger>吊销</Button>
                  </Popconfirm>
                </Space>
              ),
            },
          ]}
        />
      </Card>
    </div>
  );
};
