/**
 * Project of a body that came from a file: which controls of the generator may change it.
 *
 * Its supports and forces are set in the "Body from a file" card. A slider changes the project only when the user moved
 * it: a slider with steps cannot show every number, and reading it back would quietly replace the real one.
 */

const OF_THE_PRINTER = ['printer_profile', 'printer_bed_mm', 'nozzle_mm'];

/** `original`: the project as it is; `built`: the same project read from all controls; `moved`: names of sliders the user moved. */
export function bodySpec(original, built, moved = []) {
  const out = structuredClone(original);
  out.material = built.material;
  out.print_material = built.print_material;
  out.engine = built.engine;
  out.bionic = { ...out.bionic };
  for (const k of OF_THE_PRINTER) if (built.bionic?.[k] !== undefined) out.bionic[k] = built.bionic[k];
  out.optimizer = { ...out.optimizer };
  for (const k of ['final_check', 'final_check_solver']) if (built.optimizer?.[k] !== undefined) out.optimizer[k] = built.optimizer[k];
  out.loads = { ...out.loads };
  for (const k of ['include_self_weight', 'gravity_scales_live_load']) if (built.loads?.[k] !== undefined) out.loads[k] = built.loads[k];
  for (const path of moved.filter(k => k.startsWith('loads.') || k === 'optimizer.target_safety_factor')) {
    const [group, k] = path.split('.');
    out[group][k] = built[group][k];
  }
  return out;
}

/** Sliders and the numbers they stand for. */
export const SLIDERS = {
  'loads.gravity_g': 'rngGrav', 'loads.dynamic_factor': 'rngDyn', 'loads.self_weight_factor': 'rngSelfWeightFactor', 'loads.snow_kpa': 'rngSnow', 'loads.wind_kpa': 'rngWind', 'loads.wind_dir_deg': 'rngWindDir',
  'optimizer.target_safety_factor': 'rngSafetyFactor', 'optimizer.perturbation_strength': 'rngPerturbStrength', 'optimizer.spatial_dropout_rate': 'rngSpatialDropout', 'optimizer.ga_mutation_rate': 'rngGaMut',
  'bionic.volume_fraction': 'rngVf', 'bionic.cortical_shell_mm': 'rngCortical', 'bionic.trabecular_porosity': 'rngPorosity', 'bionic.trabecular_scale_mm': 'rngScale', 'bionic.bionic_flair': 'rngBionicFlair',
  'bionic.spatial_freedom': 'rngSpatialFreedom', 'bionic.internal_core_expansion': 'rngCoreExpansion', 'bionic.avian_core_reinforcement': 'rngAvianReinforcement', 'bionic.foam_fiber_reinforcement': 'rngFoamFiber',
  'bionic.mattheck_bio_fillet': 'rngBioFillet', 'bionic.multiscale_hierarchy': 'rngMultiscale', 'bionic.stress_streamline_ribs': 'rngStreamlineRibs', 'bionic.organic_warp_strength': 'rngOrganicWarp',
  'bionic.bionic_fenestration': 'rngFenestration', 'bionic.vascular_root_mm': 'rngVascularRoot',
};

/** The project read from the controls, with its own numbers wherever the user left the slider alone: 1.2 must not become 1.0 because the slider moves by 0.5. */
export function keepUnmoved(original, built, moved = []) {
  for (const path of Object.keys(SLIDERS)) {
    const [group, k] = path.split('.'), value = original?.[group]?.[k];
    if (!moved.includes(path) && value !== undefined && value !== null && built[group]) built[group][k] = value;
  }
  return built;
}
