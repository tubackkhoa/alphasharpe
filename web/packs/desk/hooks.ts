import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  deleteForecast,
  deleteMap,
  deletePlan,
  fetchPrices,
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
