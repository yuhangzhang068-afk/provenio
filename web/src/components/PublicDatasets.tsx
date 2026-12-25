/** 示例公开数据集入口（S3-W11）：登记 OmicsFlow gate 数据集；未就绪时用合成占位并明确标注。 */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "../api/client";
import { Badge, ErrorBox, Loading } from "./Bits";
import { navigate } from "../router";

export function PublicDatasets() {
  const client = useQueryClient();
  const catalog = useQuery({ queryKey: ["public-datasets"], queryFn: api.publicDatasets });
  const register = useMutation({
    mutationFn: (publicId: string) => api.registerPublicDataset(publicId),
    onSuccess: (data) => {
      void client.invalidateQueries({ queryKey: ["public-datasets"] });
      void client.invalidateQueries({ queryKey: ["datasets"] });
      void client.invalidateQueries({ queryKey: ["jobs"] });
      void client.invalidateQueries({ queryKey: ["consistency-status"] });
      navigate(`/analysis?dataset=${data.dataset_id}&public=1`);
    },
  });

  return (
    <div className="public-datasets" data-testid="public-datasets">
      <div className="public-datasets__head">
        <strong>示例公开数据集</strong>
        {catalog.data ? (
          catalog.data.placeholder ? (
            <Badge tone="unverified">合成占位 · OmicsFlow gate 尚未就绪</Badge>
          ) : (
            <Badge tone="verified">来自 OmicsFlow gate</Badge>
          )
        ) : null}
      </div>
      {catalog.isLoading ? <Loading rows={2} /> : null}
      {catalog.error ? <ErrorBox error={catalog.error} /> : null}
      {catalog.data?.reason ? <div className="note">{catalog.data.reason}</div> : null}
      <div className="public-datasets__list">
        {(catalog.data?.items ?? []).map((item) => {
          const registered = Boolean(item.registered_counts_id);
          return (
            <div className="public-datasets__item" key={item.id}>
              <div className="public-datasets__info">
                <div className="public-datasets__name">
                  {item.name}{" "}
                  {item.placeholder ? <Badge tone="unverified">合成占位</Badge> : null}
                </div>
                <div className="note">
                  {item.provider} · {item.organism || "—"} {item.samples ? `· ${item.samples} 个样本` : ""}
                </div>
                <div className="note">{item.description}</div>
                {item.not_ready_reason ? (
                  <div className="note public-datasets__reason">未就绪原因：{item.not_ready_reason}</div>
                ) : null}
              </div>
              <div className="toolbar">
                {registered ? (
                  <>
                    <Badge tone="verified">已登记</Badge>
                    <button
                      type="button"
                      className="btn btn--sm btn--primary"
                      data-testid="public-go-analysis"
                      onClick={() =>
                        navigate(`/analysis?dataset=${item.registered_counts_id}&public=1`)
                      }
                    >
                      去分析页一键通关
                    </button>
                  </>
                ) : (
                  <button
                    type="button"
                    className="btn btn--primary"
                    data-testid="public-register"
                    disabled={register.isPending}
                    onClick={() => register.mutate(item.id)}
                  >
                    {register.isPending ? "正在登记…" : "一键登记示例数据集"}
                  </button>
                )}
              </div>
            </div>
          );
        })}
      </div>
      {register.error ? <ErrorBox error={register.error} /> : null}
    </div>
  );
}
