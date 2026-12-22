import { useQuery } from "@tanstack/react-query";
import { ReactNode, useState } from "react";
import { api, ChatResult, Constraints, Restaurant } from "@/services/api";
import { categories, MarketplaceDishes, RestaurantCards } from "./discover";
import { Icon } from "./icons";
import heroPhoto from "./images/storefront.webp";

type StorefrontProps = {
  token: string;
  city?: string;
  search: string;
  answer?: ChatResult;
  waiting: boolean;
  busy: boolean;
  quantities: ReadonlyMap<string, number>;
  children: ReactNode;
  activity: ReactNode;
  openMenu: (restaurant: Restaurant) => void;
  openDiscover: () => void;
  browse: () => void;
  add: (dish: string, constraints?: Constraints) => void;
};

export function Storefront({
  token, city, search, answer, waiting, busy, quantities, children, activity, openMenu, openDiscover, browse, add,
}: StorefrontProps) {
  const [cuisine, setCuisine] = useState("");
  const [veg, setVeg] = useState(false);
  const [budget, setBudget] = useState(false);
  const [fast, setFast] = useState(false);
  const params = new URLSearchParams({ limit: "12" });
  if (city) params.set("city", city);
  if (search) params.set("text", search);
  if (cuisine) params.set("cuisine", cuisine);
  if (veg) params.set("dietary_preference", "veg");
  if (budget) params.set("max_price", "300");
  if (fast) params.set("max_eta_minutes", "30");
  const query = params.toString();
  const catalog = useQuery({
    queryKey: ["catalog", token, "storefront", query],
    queryFn: ({ signal }) => api<Restaurant[]>(`/api/restaurants?${query}`, { signal }),
    enabled: !answer && !waiting,
  });
  const restaurants = answer ? answer.recommendations : catalog.data ?? [];
  // Genie matches carry server-issued order constraints. Refinements further narrow
  // the displayed cards while the original constraints still travel with every add.
  const visible = answer ? restaurants.map(restaurant => ({
    ...restaurant,
    matching_dishes: restaurant.matching_dishes.filter(dish =>
      (!veg || dish.veg_type === "veg") &&
      (!budget || dish.price <= 300) &&
      (!fast || (dish.eta_minutes != null && dish.eta_minutes <= 30)),
    ),
  })).filter(restaurant => restaurant.matching_dishes.length > 0) : restaurants;

  function selectCuisine(value: string) {
    browse();
    setCuisine(current => current === value ? "" : value);
  }

  function resetFilters() {
    setCuisine("");
    setVeg(false);
    setBudget(false);
    setFast(false);
  }

  function resetBrowse() {
    resetFilters();
    browse();
  }

  return <div className="storefront">
    <section className={`storefront-entry${answer || waiting || search ? " storefront-entry-compact" : ""}`}>
      <div className="storefront-intro">
        <h1>What are you craving?</h1>
        {!(answer || waiting || search) && <p>Find a local favourite or ask Genie to help you choose.</p>}
        {children}
      </div>
      {!answer && !waiting && !search && <div className="storefront-photo" style={{ backgroundImage: `url(${heroPhoto.src})` }} aria-hidden="true" />}
    </section>

    {!answer && !waiting && <section className="cuisine-section" aria-labelledby="cuisine-title">
      <div className="section-heading"><h2 id="cuisine-title">Browse by cuisine</h2></div>
      <div className="cuisine-tiles">{categories.map(category =>
        <button key={category.value} type="button" aria-pressed={cuisine === category.value} onClick={() => selectCuisine(category.value)}>
          <img src={category.photo.src} alt="" /><span>{category.label}</span>
        </button>,
      )}</div>
    </section>}

    {activity}
    {!waiting && <section className="market-results" aria-labelledby="market-results-heading">
      <div className="section-heading">
        <div>
          <h2 id="market-results-heading">{answer ? "Genie matches" : search ? `Results for “${search}”` : cuisine || "Dishes near you"}</h2>
          {!answer && !search && city && <p>From open restaurants in {city}</p>}
        </div>
        {answer ? <button className="text-action" type="button" disabled={busy} onClick={resetBrowse}>Browse all dishes <Icon name="arrow" /></button>
          : <button className="text-action" type="button" onClick={openDiscover}>Explore restaurants <Icon name="arrow" /></button>}
      </div>
      <div className="market-filters" aria-label="Dish filters">
        <button type="button" aria-pressed={veg} onClick={() => setVeg(!veg)}><span className="diet-dot veg" /> Veg</button>
        <button type="button" aria-pressed={budget} onClick={() => setBudget(!budget)}>Dishes under ₹300</button>
        <button type="button" aria-pressed={fast} onClick={() => setFast(!fast)}><Icon name="clock" /> Within 30 min</button>
        {(veg || budget || fast || (!answer && (cuisine || search))) &&
          <button type="button" className="reset-filters" onClick={answer ? resetFilters : resetBrowse}>Reset filters</button>}
      </div>
      {answer && <ConstraintLabels constraints={answer.constraints} />}
      {!answer && catalog.isPending && <div className="catalog-placeholder" role="status">Finding dishes near you…</div>}
      {!answer && catalog.error && <div className="catalog-placeholder"><p role="alert" className="error">{catalog.error.message}</p>
        <button type="button" className="secondary" onClick={() => void catalog.refetch()}>Try again</button></div>}
      {(answer || catalog.isSuccess) && !visible.length && <p className="catalog-placeholder">
        {answer ? "No dishes to display for this turn. Try another request or browse the full catalog." : "No open restaurants match this search and your food preferences."}
      </p>}
      {!!visible.length && <MarketplaceDishes restaurants={visible} quantities={quantities} busy={busy}
        add={dish => add(dish, answer?.constraints)} />}
    </section>}

    {!answer && !waiting && !search && !cuisine && !veg && !budget && !fast && !!restaurants.length &&
      <section className="nearby-restaurants" aria-labelledby="nearby-heading">
        <div className="section-heading"><h2 id="nearby-heading">Open restaurants</h2>
          <button className="text-action" onClick={openDiscover}>See all restaurants <Icon name="arrow" /></button>
        </div>
        <RestaurantCards restaurants={restaurants.slice(0, 4)} open={openMenu} />
      </section>}
  </div>;
}

function ConstraintLabels({ constraints }: { constraints?: Constraints }) {
  if (!constraints) return null;
  const labels = [
    constraints.dietary_preference === "veg" ? "Vegetarian order" : constraints.dietary_preference === "jain" ? "Jain order" : null,
    constraints.hard_budget == null ? null : `₹${constraints.hard_budget} order limit`,
    constraints.max_eta_minutes == null ? null : `${constraints.max_eta_minutes} min delivery limit`,
    ...(constraints.request_allergens ?? []).map(allergen => `Exclude ${allergen.replaceAll("_", " ")}`),
  ].filter(Boolean);
  return labels.length ? <ul className="constraint-labels" aria-label="Genie order constraints">
    {labels.map(label => <li key={label}>{label}</li>)}
  </ul> : null;
}
