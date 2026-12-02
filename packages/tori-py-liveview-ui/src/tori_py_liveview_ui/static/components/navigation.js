// Compute focus movement only. Each component owns focus and activation.
export const navigationIndex = (key, index, count, axis = "vertical") => {
  switch (key) {
    case "Home": return 0;
    case "End": return count - 1;
    case axis === "horizontal" ? "ArrowRight" : "ArrowDown":
      return index >= count - 1 ? 0 : index + 1;
    case axis === "horizontal" ? "ArrowLeft" : "ArrowUp":
      return index <= 0 ? count - 1 : index - 1;
    default: return null;
  }
};
