import axios from "axios";

export function fetchHealth(): Promise<unknown> {
  return axios.get("/health");
}
