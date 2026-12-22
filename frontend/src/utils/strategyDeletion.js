import { deleteJob, listStrategyJobs } from '@/api/runs';
import { deleteStrategy } from '@/api/strategyFiles';
import {
  getStrategyAliasIds,
  getStrategyRenameMap,
  resolveCurrentStrategyId,
  syncStrategyRenameMap
} from '@/utils/strategyRenameMap';

const JOB_PAGE_SIZE = 200;
const DELETE_BATCH_SIZE = 10;
const MAX_PURGE_ROUNDS = 500;

function extractResponseText(error) {
  const data = error?.response?.data;
  if (typeof data === 'string') {
    return data;
  }
  if (data && typeof data === 'object') {
    const msg = data?.error?.message || data?.message || '';
    return String(msg || '');
  }
  return '';
}

function toMethodNotAllowedMessage(error, endpointDesc) {
  const status = error?.response?.status;
  if (!(status === 405 || status === 501)) {
    return '';
  }
  const rawText = extractResponseText(error);
  if (/method not allowed/i.test(rawText)) {
    return `后端未支持 ${endpointDesc}（HTTP ${status}）`;
  }
  return `后端接口不可用：${endpointDesc}（HTTP ${status}）`;
}

function unwrapPayload(payload) {
  if (!payload || typeof payload !== 'object') {
    return payload;
  }
  if (Array.isArray(payload)) {
    return payload;
  }
  if (payload.data !== undefined && payload.data !== null) {
    return payload.data;
  }
  return payload;
}

function normalizeJobs(payload) {
  const root = unwrapPayload(payload);
  if (!root) {
    return [];
  }

  if (Array.isArray(root)) {
    return root;
  }

  if (Array.isArray(root.jobs)) {
    return root.jobs;
  }

  if (Array.isArray(root.items)) {
    return root.items;
  }

  return [];
}

function chunkList(list, size) {
  const output = [];
  for (let i = 0; i < list.length; i += size) {
    output.push(list.slice(i, i + size));
  }
  return output;
}

async function purgeJobsForStrategy(strategyId) {
  let deleted = 0;
  for (let round = 0; round < MAX_PURGE_ROUNDS; round += 1) {
    let response;
    try {
      response = await listStrategyJobs(strategyId, {
        limit: JOB_PAGE_SIZE,
        offset: 0
      });
    } catch (error) {
      const status = error?.response?.status;
      if (status === 404) {
        return deleted;
      }
      const notAllowedMsg = toMethodNotAllowedMessage(error, 'GET /api/runs/strategy/{id}');
      if (notAllowedMsg) {
        throw new Error(notAllowedMsg);
      }
      throw error;
    }
    const jobs = normalizeJobs(response);
    const jobIds = Array.from(new Set(
      jobs
        .map((item) => String(item?.job_id || '').trim())
        .filter(Boolean)
    ));

    if (!jobIds.length) {
      return deleted;
    }

    const batches = chunkList(jobIds, DELETE_BATCH_SIZE);
    for (let i = 0; i < batches.length; i += 1) {
      const batch = batches[i];
      await Promise.all(batch.map(async (jobId) => {
        try {
          await deleteJob(jobId);
        } catch (error) {
          const status = error?.response?.status;
          if (status !== 404) {
            const notAllowedMsg = toMethodNotAllowedMessage(error, 'DELETE /api/runs/{id}');
            if (notAllowedMsg) {
              throw new Error(`${notAllowedMsg}，无法执行“删除策略时同步删除历史任务”`);
            }
            throw error;
          }
        }
      }));
      deleted += batch.length;
    }
  }

  throw new Error(`删除策略 ${strategyId} 的历史任务超出上限，请重试`);
}

function parseConflictError(error) {
  const status = error?.response?.status;
  if (status !== 409) {
    return '';
  }
  const data = error?.response?.data;
  if (!data) {
    return '';
  }
  if (typeof data === 'string') {
    return data;
  }
  const msg = data?.error?.message || data?.message || '';
  return String(msg || '').trim();
}

/* 改名别名展开：入参可以是 uuid / 工作台 stem / 改名前的旧别名，出参一律是
 * legacy 侧真身打头的去重目标集（[0] 即真身，其余是别名）。
 */
async function resolveTargetIds(rawId) {
  await syncStrategyRenameMap();
  const renameMap = getStrategyRenameMap();
  const canonicalId = resolveCurrentStrategyId(rawId, renameMap) || rawId;
  const aliasIds = getStrategyAliasIds(canonicalId, renameMap);
  return Array.from(new Set([canonicalId, ...aliasIds])).filter(Boolean);
}

/**
 * 只清历史运行、不删策略本身。
 *
 * 落点（P2 裁决①）：统一删除走 `DELETE /api/strategies/<uuid>`，它只摘登记表行 +
 * 工作台源码文件/meta，**从不**碰历史 legacy 回测任务与产物；统一删除确认框里
 * 「同时清理历史运行产物」（默认不勾）这一步先调本函数，再走统一删除端点。
 * 入参用登记表行的 `ref_id`（统一运行链就是按 `strategy_id = ref_id` 落 job 的，
 * 见 app/strategies_engines.py 的 `body = {"strategy_id": row["ref_id"]}`）。
 */
export async function purgeStrategyRuns(strategyId) {
  const rawId = String(strategyId || '').trim();
  if (!rawId) {
    throw new Error('策略 ID 不能为空');
  }

  const targetIds = await resolveTargetIds(rawId);
  let deletedJobs = 0;
  for (let i = 0; i < targetIds.length; i += 1) {
    deletedJobs += await purgeJobsForStrategy(targetIds[i]);
  }

  return {
    strategyId: targetIds[0],
    deletedJobs
  };
}

export async function deleteStrategyCascade(strategyId) {
  const rawId = String(strategyId || '').trim();
  if (!rawId) {
    throw new Error('策略 ID 不能为空');
  }

  const targetIds = await resolveTargetIds(rawId);
  const canonicalId = targetIds[0];

  let deletedJobs = 0;
  for (let i = 0; i < targetIds.length; i += 1) {
    deletedJobs += await purgeJobsForStrategy(targetIds[i]);
  }

  try {
    await deleteStrategy(canonicalId);
  } catch (error) {
    const deleteNotAllowedMsg = toMethodNotAllowedMessage(error, 'DELETE /api/strategy-files/{id}');
    if (deleteNotAllowedMsg) {
      throw new Error(`${deleteNotAllowedMsg}，请后端补齐删除策略接口`);
    }

    const conflictMsg = parseConflictError(error);
    if (!conflictMsg) {
      throw error;
    }

    // 后端可能在短时间内仍读取到残留引用，冲突时再做一次清理并重试。
    for (let i = 0; i < targetIds.length; i += 1) {
      deletedJobs += await purgeJobsForStrategy(targetIds[i]);
    }
    await deleteStrategy(canonicalId);
  }

  return {
    strategyId: canonicalId,
    deletedJobs
  };
}
