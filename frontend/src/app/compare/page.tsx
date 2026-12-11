"use client";

import { useEffect, useState } from "react";
import { AlertCircle, Loader2, Scale } from "lucide-react";

import { ComparisonScorecard } from "@/components/ComparisonScorecard";
import {
  COMPARISON_PRESETS,
  type ComparisonPreset,
  VehicleSelector,
} from "@/components/VehicleSelector";
import { compareVehicles, fetchVehicles } from "@/lib/api";
import type {
  CompareVehicleInput,
  VehicleCompareResponse,
  VehicleOption,
} from "@/types/rag";

export default function ComparePage() {
  const [catalog, setCatalog] = useState<VehicleOption[]>([]);
  const [compareSecondCar, setCompareSecondCar] = useState(true);
  const [vehicleA, setVehicleA] = useState<CompareVehicleInput>(
    COMPARISON_PRESETS[0].vehicleA,
  );
  const [vehicleB, setVehicleB] = useState<CompareVehicleInput>(
    COMPARISON_PRESETS[0].vehicleB,
  );
  const [result, setResult] = useState<VehicleCompareResponse | null>(null);
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    void fetchVehicles({ limit: 1500 })
      .then((res) => {
        if (active && res.vehicles) {
          setCatalog(res.vehicles);
        }
      })
      .catch(() => {
        // Catalog is optional enhancement; manual inputs and presets still work
      });
    return () => {
      active = false;
    };
  }, []);

  const runComparison = async (vehicles: CompareVehicleInput[]) => {
    setIsLoading(true);
    setError(null);
    try {
      const response = await compareVehicles({ vehicles });
      setResult(response);
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "Unable to complete safety report request.",
      );
    } finally {
      setIsLoading(false);
    }
  };

  const handleSwap = () => {
    setVehicleA(vehicleB);
    setVehicleB(vehicleA);
  };

  const handleSelectPreset = (preset: ComparisonPreset) => {
    setCompareSecondCar(true);
    setVehicleA(preset.vehicleA);
    setVehicleB(preset.vehicleB);
    void runComparison([preset.vehicleA, preset.vehicleB]);
  };

  return (
    <div className="space-y-6">
      <VehicleSelector
        vehicleA={vehicleA}
        vehicleB={vehicleB}
        compareSecondCar={compareSecondCar}
        catalog={catalog}
        isLoading={isLoading}
        onChangeA={setVehicleA}
        onChangeB={setVehicleB}
        onToggleSecondCar={setCompareSecondCar}
        onSwap={handleSwap}
        onSelectPreset={handleSelectPreset}
        onSubmit={() =>
          void runComparison(
            compareSecondCar ? [vehicleA, vehicleB] : [vehicleA],
          )
        }
      />

      {error && (
        <div
          role="alert"
          className="flex items-start gap-2.5 rounded-xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-800 print:hidden"
        >
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-600" />
          <div>
            <div className="font-semibold">Comparison failed</div>
            <p className="mt-0.5 text-xs text-rose-700">{error}</p>
          </div>
        </div>
      )}

      {isLoading && (
        <div className="flex flex-col items-center justify-center gap-3 rounded-2xl border border-blue-200 bg-white py-12 text-center shadow-xs print:hidden">
          <Loader2 className="h-7 w-7 animate-spin text-blue-600" />
          <div>
            <div className="text-sm font-semibold text-slate-900">
              Querying Neo4j Knowledge Graph...
            </div>
            <p className="mt-0.5 text-xs text-slate-500">
              Aggregating recalls, urgent advisories, ODI investigations,
              HAS_DEFECT_STATS, and shared-powertrain sibling risks.
            </p>
          </div>
        </div>
      )}

      {!isLoading && result && <ComparisonScorecard data={result} />}

      {!isLoading && !result && !error && (
        <div className="flex flex-col items-center justify-center rounded-2xl border border-dashed border-slate-300 bg-white/70 px-6 py-12 text-center print:hidden">
          <div className="flex h-11 w-11 items-center justify-center rounded-full bg-blue-50 text-blue-600">
            <Scale className="h-5 w-5" />
          </div>
          <h2 className="mt-3 text-sm font-bold text-slate-900">
            {compareSecondCar
              ? "Ready to compare two vehicles"
              : "Ready to generate a single-car Safety Score report"}
          </h2>
          <p className="mt-1 max-w-md text-xs leading-relaxed text-slate-500">
            {compareSecondCar
              ? "Pick any two 2018–2026 vehicles above or click a popular matchup to generate a side-by-side Safety Scorecard with 1-click PDF and Markdown export."
              : "Pick any 2018–2026 vehicle above to generate its Safety Score report with 1-click PDF and Markdown export, or toggle on a second car to compare side-by-side."}
          </p>
        </div>
      )}
    </div>
  );
}
