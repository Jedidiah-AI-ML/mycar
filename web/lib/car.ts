"use client";

import { useParams } from "next/navigation";
import type { Schemas } from "./api";
import { useApi } from "./useApi";

export type Car = Schemas["VehicleWithRole"];

/** The car in the URL (call inside <Suspense>: params aren't known while prerendering). */
export function useCarId(): string {
  return String(useParams<{ id: string }>().id);
}

export function useCar() {
  const id = useCarId();
  const car = useApi<Car>(`/vehicles/${id}`);
  const canManage = car.data ? car.data.my_role !== "viewer" : false;
  return { id, ...car, canManage };
}

export const carName = (c: Car) => c.nickname || `${c.make} ${c.model}`;
