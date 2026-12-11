"use client";

import { useMemo } from "react";
import { ArrowLeftRight, Car, Loader2, Scale, Sparkles } from "lucide-react";

import type { CompareVehicleInput, VehicleOption } from "@/types/rag";

const DEFAULT_YEARS = [2026, 2025, 2024, 2023, 2022, 2021, 2020, 2019, 2018];
const DEFAULT_MAKES = [
  "CHEVROLET",
  "FORD",
  "HONDA",
  "HYUNDAI",
  "KIA",
  "SUBARU",
  "TESLA",
  "TOYOTA",
];

export interface ComparisonPreset {
  label: string;
  vehicleA: CompareVehicleInput;
  vehicleB: CompareVehicleInput;
}

export const COMPARISON_PRESETS: ComparisonPreset[] = [
  {
    label: "2022 Honda Civic vs. 2022 Toyota Corolla",
    vehicleA: { year: 2022, make: "HONDA", model: "CIVIC" },
    vehicleB: { year: 2022, make: "TOYOTA", model: "COROLLA" },
  },
  {
    label: "2022 Ford F-150 vs. 2022 Chevrolet Silverado 1500",
    vehicleA: { year: 2022, make: "FORD", model: "F-150" },
    vehicleB: { year: 2022, make: "CHEVROLET", model: "SILVERADO 1500" },
  },
  {
    label: "2021 Hyundai Tucson vs. 2021 Kia Sportage",
    vehicleA: { year: 2021, make: "HYUNDAI", model: "TUCSON" },
    vehicleB: { year: 2021, make: "KIA", model: "SPORTAGE" },
  },
  {
    label: "2022 Tesla Model 3 vs. 2022 Subaru Outback",
    vehicleA: { year: 2022, make: "TESLA", model: "MODEL 3" },
    vehicleB: { year: 2022, make: "SUBARU", model: "OUTBACK" },
  },
];

interface VehicleSlotProps {
  title: string;
  accentClass: string;
  value: CompareVehicleInput;
  catalog: VehicleOption[];
  disabled?: boolean;
  onChange: (next: CompareVehicleInput) => void;
}

function VehicleSlot({
  title,
  accentClass,
  value,
  catalog,
  disabled,
  onChange,
}: VehicleSlotProps) {
  const availableYears = useMemo(() => {
    if (catalog.length === 0) return DEFAULT_YEARS;
    const years = Array.from(new Set(catalog.map((v) => v.year))).sort(
      (a, b) => b - a,
    );
    return years.length > 0 ? years : DEFAULT_YEARS;
  }, [catalog]);

  const availableMakes = useMemo(() => {
    if (catalog.length === 0) return DEFAULT_MAKES;
    const filtered = catalog.filter((v) => v.year === value.year);
    const source = filtered.length > 0 ? filtered : catalog;
    const makes = Array.from(new Set(source.map((v) => v.make))).sort();
    return makes.length > 0 ? makes : DEFAULT_MAKES;
  }, [catalog, value.year]);

  const availableModels = useMemo(() => {
    if (catalog.length === 0) return [];
    return Array.from(
      new Set(
        catalog
          .filter((v) => v.year === value.year && v.make === value.make)
          .map((v) => v.model),
      ),
    ).sort();
  }, [catalog, value.year, value.make]);

  const handleYearChange = (nextYear: number) => {
    const modelsForYearMake = catalog
      .filter((v) => v.year === nextYear && v.make === value.make)
      .map((v) => v.model);
    if (modelsForYearMake.length > 0) {
      const nextModel = modelsForYearMake.includes(value.model)
        ? value.model
        : modelsForYearMake[0];
      onChange({ year: nextYear, make: value.make, model: nextModel });
      return;
    }
    const forYear = catalog.filter((v) => v.year === nextYear);
    if (forYear.length > 0) {
      onChange({
        year: nextYear,
        make: forYear[0].make,
        model: forYear[0].model,
      });
      return;
    }
    onChange({ ...value, year: nextYear });
  };

  const handleMakeChange = (nextMake: string) => {
    const modelsForMake = catalog
      .filter((v) => v.year === value.year && v.make === nextMake)
      .map((v) => v.model)
      .sort();
    onChange({
      year: value.year,
      make: nextMake,
      model:
        modelsForMake.length > 0
          ? modelsForMake.includes(value.model)
            ? value.model
            : modelsForMake[0]
          : value.model,
    });
  };

  return (
    <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-4">
      <div className="mb-3 flex items-center gap-2">
        <span
          className={`inline-flex h-6 w-6 items-center justify-center rounded-md text-xs font-bold text-white ${accentClass}`}
        >
          <Car className="h-3.5 w-3.5" />
        </span>
        <span className="text-xs font-semibold uppercase tracking-wider text-slate-600">
          {title}
        </span>
      </div>

      <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-3">
        <div>
          <label className="mb-1 block text-[11px] font-medium text-slate-500">
            Model Year
          </label>
          <select
            value={value.year}
            disabled={disabled}
            onChange={(e) => handleYearChange(Number(e.target.value))}
            className="w-full rounded-lg border border-slate-200 bg-white px-2.5 py-2 text-xs font-medium text-slate-900 focus:border-blue-500 focus:outline-none disabled:opacity-60"
          >
            {availableYears.map((yr) => (
              <option key={yr} value={yr}>
                {yr}
              </option>
            ))}
          </select>
        </div>

        <div>
          <label className="mb-1 block text-[11px] font-medium text-slate-500">
            Make
          </label>
          <select
            value={value.make}
            disabled={disabled}
            onChange={(e) => handleMakeChange(e.target.value)}
            className="w-full rounded-lg border border-slate-200 bg-white px-2.5 py-2 text-xs font-medium text-slate-900 focus:border-blue-500 focus:outline-none disabled:opacity-60"
          >
            {availableMakes.map((mk) => (
              <option key={mk} value={mk}>
                {mk}
              </option>
            ))}
          </select>
        </div>

        <div>
          <label className="mb-1 block text-[11px] font-medium text-slate-500">
            Model
          </label>
          {availableModels.length > 0 ? (
            <select
              value={
                availableModels.includes(value.model)
                  ? value.model
                  : availableModels[0]
              }
              disabled={disabled}
              onChange={(e) => onChange({ ...value, model: e.target.value })}
              className="w-full rounded-lg border border-slate-200 bg-white px-2.5 py-2 text-xs font-medium text-slate-900 focus:border-blue-500 focus:outline-none disabled:opacity-60"
            >
              {availableModels.map((md) => (
                <option key={md} value={md}>
                  {md}
                </option>
              ))}
            </select>
          ) : (
            <input
              type="text"
              value={value.model}
              disabled={disabled}
              onChange={(e) =>
                onChange({ ...value, model: e.target.value.toUpperCase() })
              }
              placeholder="e.g. CIVIC"
              className="w-full rounded-lg border border-slate-200 bg-white px-2.5 py-2 text-xs font-medium text-slate-900 placeholder:text-slate-400 focus:border-blue-500 focus:outline-none disabled:opacity-60"
            />
          )}
        </div>
      </div>
    </div>
  );
}

interface VehicleSelectorProps {
  vehicleA: CompareVehicleInput;
  vehicleB: CompareVehicleInput;
  compareSecondCar: boolean;
  catalog: VehicleOption[];
  isLoading: boolean;
  onChangeA: (next: CompareVehicleInput) => void;
  onChangeB: (next: CompareVehicleInput) => void;
  onToggleSecondCar: (enabled: boolean) => void;
  onSwap: () => void;
  onSelectPreset: (preset: ComparisonPreset) => void;
  onSubmit: () => void;
}

export function VehicleSelector({
  vehicleA,
  vehicleB,
  compareSecondCar,
  catalog,
  isLoading,
  onChangeA,
  onChangeB,
  onToggleSecondCar,
  onSwap,
  onSelectPreset,
  onSubmit,
}: VehicleSelectorProps) {
  const canSubmit =
    Boolean(vehicleA.make.trim() && vehicleA.model.trim()) &&
    (!compareSecondCar || Boolean(vehicleB.make.trim() && vehicleB.model.trim())) &&
    !isLoading;

  return (
    <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs sm:p-6 print:hidden">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold tracking-tight text-slate-900 sm:text-2xl">
            Side by Side Car Safety Comparison
          </h1>
          <p className="mt-1 text-sm text-slate-600">
            Generate a single-car Safety Score report or toggle a second car to
            compare NHTSA recalls, urgent Do Not Drive / Park Outside advisories,
            ODI investigations, owner-reported defect stats (
            <code className="rounded bg-slate-100 px-1 py-0.5 text-xs">
              HAS_DEFECT_STATS
            </code>
            ), and shared-powertrain sibling risks directly from Neo4j.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          {catalog.length > 0 && (
            <span className="rounded-full border border-emerald-200 bg-emerald-50 px-2.5 py-1 text-[11px] font-medium text-emerald-700">
              {catalog.length.toLocaleString()} vehicles in graph
            </span>
          )}

          {/* Toggle Switch for Second Car */}
          <label className="inline-flex cursor-pointer items-center gap-2.5 rounded-full border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs font-medium text-slate-700 select-none hover:border-blue-300">
            <input
              type="checkbox"
              role="switch"
              aria-checked={compareSecondCar}
              checked={compareSecondCar}
              disabled={isLoading}
              onChange={(e) => onToggleSecondCar(e.target.checked)}
              className="sr-only"
            />
            <span
              className={`relative inline-flex h-5 w-9 shrink-0 items-center rounded-full transition-colors ${
                compareSecondCar ? "bg-blue-600" : "bg-slate-300"
              }`}
            >
              <span
                className={`inline-block h-3.5 w-3.5 transform rounded-full bg-white shadow-xs transition-transform ${
                  compareSecondCar ? "translate-x-4.5" : "translate-x-1"
                }`}
              />
            </span>
            <span>Compare with a second car</span>
          </label>
        </div>
      </div>

      {/* Vehicle Pickers */}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          if (canSubmit) onSubmit();
        }}
        className="mt-5 space-y-4"
      >
        {compareSecondCar ? (
          <div className="grid grid-cols-1 items-center gap-3 lg:grid-cols-[1fr_auto_1fr]">
            <VehicleSlot
              title="Vehicle A"
              accentClass="bg-blue-600"
              value={vehicleA}
              catalog={catalog}
              disabled={isLoading}
              onChange={onChangeA}
            />

            <div className="flex justify-center">
              <button
                type="button"
                onClick={onSwap}
                disabled={isLoading}
                title="Swap vehicles"
                aria-label="Swap Vehicle A and Vehicle B"
                className="inline-flex h-9 w-9 items-center justify-center rounded-full border border-slate-200 bg-white text-slate-600 shadow-xs transition-colors hover:border-blue-300 hover:bg-blue-50 hover:text-blue-700 disabled:opacity-50"
              >
                <ArrowLeftRight className="h-4 w-4" />
              </button>
            </div>

            <VehicleSlot
              title="Vehicle B"
              accentClass="bg-indigo-600"
              value={vehicleB}
              catalog={catalog}
              disabled={isLoading}
              onChange={onChangeB}
            />
          </div>
        ) : (
          <VehicleSlot
            title="Selected Vehicle (Single-Car Safety Report)"
            accentClass="bg-blue-600"
            value={vehicleA}
            catalog={catalog}
            disabled={isLoading}
            onChange={onChangeA}
          />
        )}

        <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="inline-flex items-center gap-1 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
              <Sparkles className="h-3 w-3 text-blue-500" />
              Popular matchups:
            </span>
            {COMPARISON_PRESETS.map((preset) => (
              <button
                key={preset.label}
                type="button"
                disabled={isLoading}
                onClick={() => onSelectPreset(preset)}
                className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1 text-[11px] font-medium text-slate-700 transition-colors hover:border-blue-300 hover:bg-blue-50 hover:text-blue-800 disabled:opacity-50"
              >
                {preset.label}
              </button>
            ))}
          </div>

          <button
            type="submit"
            disabled={!canSubmit}
            className="inline-flex items-center gap-2 rounded-xl bg-blue-600 px-5 py-2.5 text-sm font-semibold text-white shadow-xs transition-colors hover:bg-blue-700 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {isLoading ? (
              <Loader2 className="h-4 w-4 animate-spin" />
            ) : (
              <Scale className="h-4 w-4" />
            )}
            {compareSecondCar
              ? "Compare Safety Profiles"
              : "Generate Safety Score Report"}
          </button>
        </div>
      </form>
    </section>
  );
}
