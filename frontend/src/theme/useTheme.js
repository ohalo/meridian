import { ref, readonly } from 'vue';
import { createThemeController, AUTO } from './engine';

let controller = null;
const theme = ref('day');
const mode = ref(AUTO);

export function ensureTheme() {
  if (controller) return;
  controller = createThemeController();
  theme.value = controller.theme();
  mode.value = controller.mode();
  controller.onChange((t) => {
    theme.value = t;
  });
}

export function useTheme() {
  ensureTheme();
  return {
    theme: readonly(theme),
    mode: readonly(mode),
    cycle() {
      mode.value = controller.cycle();
    },
  };
}

export function __resetThemeForTest() {
  if (controller) controller.destroy();
  controller = null;
  theme.value = 'day';
  mode.value = AUTO;
}
