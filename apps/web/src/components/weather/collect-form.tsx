"use client";

import { XIcon } from "lucide-react";
import { useRouter } from "next/navigation";
import { type KeyboardEvent, useActionState, useEffect, useRef, useState } from "react";
import { toast } from "sonner";
import { type CollectState, collectWeather } from "@/app/actions";
import { Button } from "@/components/ui/button";
import type { CollectionRun } from "@/lib/api/client";

const MAX_CITIES = 25;

/**
 * Names cities as chips: Enter or a comma adds one, Backspace on an empty field removes the last.
 * With no city named, the API collects the 10 cities from the exercise.
 */
export function CollectForm() {
  const [state, formAction, pending] = useActionState(collectWeather, {
    status: "idle",
  });
  const [cities, setCities] = useState<string[]>([]);
  const [draft, setDraft] = useState("");
  const router = useRouter();
  // Set while the submit button is being pressed. Turning the draft into a chip on that blur would
  // grow the field, once chips wrap to a new line, and move the button away before the click
  // lands; the draft is submitted as it is instead.
  const pressingSubmit = useRef(false);

  useEffect(() => {
    announce(state);
    if (state.status === "collected") {
      setCities([]);
      setDraft("");
      // Point the ranking at the cities that were just collected.
      const params = new URLSearchParams(window.location.search);
      params.set("collected", collectedCities(state.run).join(","));
      router.replace(`/?${params}`, { scroll: false });
    }
  }, [state, router]);

  function addDraft() {
    const name = draft.trim().replace(/,$/, "").trim();
    const isNew = !cities.some((city) => city.toLowerCase() === name.toLowerCase());
    if (name && isNew && cities.length < MAX_CITIES) setCities([...cities, name]);
    setDraft("");
  }

  function onKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key === "Enter" || event.key === ",") {
      if (!draft.trim()) return; // An empty Enter submits the form.
      event.preventDefault();
      addDraft();
    } else if (event.key === "Backspace" && !draft && cities.length > 0) {
      setCities(cities.slice(0, -1));
    }
  }

  return (
    <form action={formAction} className="space-y-3" aria-describedby="collect-hint">
      <div className="flex flex-col gap-3 sm:flex-row">
        <label
          htmlFor="city-input"
          className="flex min-h-12 flex-1 flex-wrap items-center gap-1.5 rounded-xl border border-input bg-card px-3 py-2 transition-colors focus-within:border-ring"
        >
          <span className="sr-only">Cities to collect</span>
          {cities.map((city) => (
            <span
              key={city}
              className="inline-flex items-center gap-1 rounded-md bg-secondary py-1 pr-1 pl-2.5 text-sm"
            >
              {city}
              <input type="hidden" name="city" value={city} />
              <button
                type="button"
                onClick={() => setCities(cities.filter((c) => c !== city))}
                className="rounded p-0.5 text-muted-foreground hover:text-foreground focus-visible:outline-2"
                aria-label={`Remove ${city}`}
              >
                <XIcon className="size-3.5" />
              </button>
            </span>
          ))}
          <input
            id="city-input"
            name="city"
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
            onKeyDown={onKeyDown}
            onBlur={() => {
              if (!pressingSubmit.current) addDraft();
              pressingSubmit.current = false;
            }}
            placeholder={cities.length ? "Add another city" : "Lisbon, Buenos Aires, Nairobi…"}
            autoComplete="off"
            maxLength={100}
            className="min-w-40 flex-1 bg-transparent py-1 text-base outline-none placeholder:text-muted-foreground/70"
          />
        </label>
        <Button
          type="submit"
          disabled={pending}
          onPointerDown={() => {
            pressingSubmit.current = true;
          }}
          className="h-12 rounded-xl px-5 text-base"
        >
          {pending ? "Collecting…" : "Collect weather"}
        </Button>
      </div>
      <p id="collect-hint" className="text-sm text-muted-foreground">
        {cities.length || draft
          ? "Any city works: names the exercise does not list are located with Open-Meteo."
          : "Leave it empty to collect the 10 cities from the exercise."}
      </p>
    </form>
  );
}

function announce(state: CollectState) {
  if (state.status === "error") {
    toast.error(state.message);
  } else if (state.status === "collected") {
    const { run } = state;
    const failures = run.failures.map((f) => `${f.city}: ${f.reason}`).join(" ");
    if (run.status === "failed") {
      toast.error("Collected no city.", { description: failures });
      return;
    }
    const summary = `Collected ${listCities(collectedCities(run))}. Highlighted in the ranking.`;
    if (run.status === "succeeded") toast.success(summary);
    else toast.warning(summary, { description: failures });
  }
}

function collectedCities(run: CollectionRun): string[] {
  const failed = new Set(run.failures.map((failure) => failure.city));
  return run.requested_cities.filter((city) => !failed.has(city));
}

/** "Lisbon", "Lisbon and Tokyo", or "10 cities". */
function listCities(cities: string[]): string {
  if (cities.length > 3) return `${cities.length} cities`;
  return new Intl.ListFormat("en", { type: "conjunction" }).format(cities);
}
