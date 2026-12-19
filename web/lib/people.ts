/** Colleagues' names from the session, filled in once before any page renders. */
let PEOPLE: Record<string, string> = {};

export function setPeopleNames(names: Record<string, string> | undefined): void {
  PEOPLE = names ?? {};
}

/** user:<id> -> their name, or undefined when they are no longer in this company. */
export function personName(key: string): string | undefined {
  return PEOPLE[key];
}
