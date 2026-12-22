import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { queryKeys } from '@/lib/queryKeys';
import {
  createAutomation,
  deleteAutomation,
  listAutomations,
  pauseAutomation,
  resumeAutomation,
  triggerAutomation,
  updateAutomation,
} from '@/pages/Automations/utils/api';
import type { Automation, AutomationUpdatePayload } from '@/types/automation';
import {
  deleteBacktest,
  deleteForecast,
  deleteMap,
  deletePlan,
  fetchPrices,
  getBacktest,
  listBacktests,
  listEconomicEvents,
  listForecasts,
  listOfficialItems,
  listOfficials,
  listPlans,
  setFollow,
  setPlanStatus,
  type DeskPrice,
  type PlanStatus,
} from './api';
import { deskKeys } from './keys';
import { isMonitor, type MonitorPayload } from './monitors';

export function useDeskPlans(status: PlanStatus) {
  return useQuery({ queryKey: deskKeys.plans(status), queryFn: () => listPlans(status), staleTime: 15_000 });
}

/** Close or reopen a plan; every list refreshes, since a plan moves between them. */
export function useSetPlanStatus() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ planId, status }: { planId: string; status: 'open' | 'closed' }) => setPlanStatus(planId, status),
    onSettled: () => queryClient.invalidateQueries({ queryKey: deskKeys.all }),
  });
}

export function useDeletePlan() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (planId: string) => deletePlan(planId),
    onSettled: () => queryClient.invalidateQueries({ queryKey: deskKeys.all }),
  });
}

/**
 * The live price of one symbol, refreshed every minute while shown. Every card
 * asks on its own; the reads are cheap and cached per symbol.
 */
export function useDeskPrice(symbol: string | null): DeskPrice | null {
  const key = symbol ? symbol.trim().toUpperCase() : null;
  const { data } = useQuery({
    queryKey: deskKeys.prices(key ? [key] : []),
    queryFn: () => fetchPrices(key ? [key] : []),
    enabled: !!key,
    staleTime: 30_000,
    refetchInterval: 60_000,
    refetchIntervalInBackground: false,
  });
  return key && data ? (data[key] ?? null) : null;
}

/** The user's forecasts of recurring events, their record, and the reasoning maps kept from them. */
export function useDeskForecasts(enabled: boolean) {
  return useQuery({ queryKey: deskKeys.forecasts(), queryFn: listForecasts, staleTime: 15_000, enabled });
}

export function useDeleteForecast() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (forecastId: string) => deleteForecast(forecastId),
    onSettled: () => queryClient.invalidateQueries({ queryKey: deskKeys.forecasts() }),
  });
}

/** The classified economic events between two days, refreshed while shown so an actual appears soon after its release. */
export function useEconomicEvents(from: string, to: string) {
  return useQuery({
    queryKey: deskKeys.calendar(from, to),
    queryFn: () => listEconomicEvents(from, to),
    staleTime: 5 * 60_000,
    refetchInterval: 10 * 60_000,
    refetchIntervalInBackground: false,
  });
}

/** Forget one reasoning map: the next forecast of its series no longer reads it. */
export function useDeleteMap() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (mapId: string) => deleteMap(mapId),
    onSettled: () => queryClient.invalidateQueries({ queryKey: deskKeys.forecasts() }),
  });
}

/** The central bank roster, marked with what the user follows. */
export function useOfficials() {
  return useQuery({ queryKey: deskKeys.officials(), queryFn: listOfficials, staleTime: 60_000 });
}

/** What the agent recorded for the followed officials, newest first. */
export function useOfficialItems() {
  return useQuery({ queryKey: deskKeys.officialItems(), queryFn: listOfficialItems, staleTime: 30_000 });
}

export function useSetFollow() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ key, follow }: { key: string; follow: boolean }) => setFollow(key, follow),
    onSettled: () => queryClient.invalidateQueries({ queryKey: deskKeys.officials() }),
  });
}

/** The user's saved backtests, newest first, without their reports. */
export function useBacktests() {
  return useQuery({ queryKey: deskKeys.backtests(), queryFn: listBacktests, staleTime: 30_000 });
}

/** One backtest with its report. A saved run never changes, so it is read once. */
export function useBacktest(id: string | null) {
  return useQuery({
    queryKey: deskKeys.backtest(id ?? ''),
    queryFn: () => getBacktest(id ?? ''),
    enabled: !!id,
    staleTime: Infinity,
  });
}

export function useDeleteBacktest() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => deleteBacktest(id),
    onSettled: () => queryClient.invalidateQueries({ queryKey: deskKeys.backtests(), exact: true }),
  });
}

// ----------------------------------------------------------------------------
// Monitors ride the base's automations: a monitor is a cron automation whose
// metadata carries `desk_monitor`, so it runs, delivers and shows on the
// Automations page like any other, and the pack keeps no scheduler. Its reads
// sit under the automations' keys, so a change made there refreshes them here.

const PAGE = 100;

/** The user's monitors, read through every page of their automations. */
export function useMonitors() {
  return useQuery({
    queryKey: [...queryKeys.automations.lists(), 'desk-monitors'],
    queryFn: async () => {
      const found: Automation[] = [];
      for (let offset = 0; ; offset += PAGE) {
        const { data } = await listAutomations({ limit: PAGE, offset });
        found.push(...data.automations.filter(isMonitor));
        if (data.automations.length < PAGE || offset + PAGE >= data.total) return found;
      }
    },
    staleTime: 30_000,
  });
}

function useAutomationMutation<T>(fn: (args: T) => Promise<unknown>) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: fn,
    onSettled: () => queryClient.invalidateQueries({ queryKey: queryKeys.automations.all }),
  });
}

/** Create a monitor, or with `id` save an edit of one. */
export const useSaveMonitor = () =>
  useAutomationMutation(async ({ id, payload }: { id?: string; payload: MonitorPayload }) => {
    if (!id) return (await createAutomation(payload)).data;
    // An automation keeps its kind of trigger for life, so an edit leaves it out.
    const { trigger_type: _kind, ...rest } = payload;
    return (await updateAutomation(id, rest as AutomationUpdatePayload)).data;
  });

export const useDeleteMonitor = () => useAutomationMutation((id: string) => deleteAutomation(id));
export const usePauseMonitor = () =>
  useAutomationMutation((args: { id: string; paused: boolean }) =>
    args.paused ? pauseAutomation(args.id) : resumeAutomation(args.id),
  );
export const useRunMonitor = () => useAutomationMutation((id: string) => triggerAutomation(id));
