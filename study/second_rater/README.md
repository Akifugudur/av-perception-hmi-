# Second-rater kit

22 episodes where the HMI and the ground-truth reference disagreed. A second person
labels each one **blind** (without seeing `first_rater_verdicts.csv` or `study/clips.md`).
Agreement with the first rater is reported as Cohen's kappa
(`study/preregistration.md`, section 8).

The images are derived from nuScenes and are not in this repository (the licence does
not allow redistribution). They are built locally into `C:\Users\mehme\av-hmi-second-rater\`
together with a copy of `episodes_to_rate.csv`. Send that folder to the rater, not the repo.

## Files

- `episodes_to_rate.csv`: id, scene, time (s), what the comparison tool says, image,
  and empty `verdict` / `comment` columns for the rater.
- `first_rater_verdicts.csv`: the first rater's verdicts (the key). Do not share.

## Instructions for the rater

Each image is one camera frame from a car's front camera, at the moment where the
automated system and a reference disagree. The top line says what the reference
(computed from hand-labelled object positions) wants and what the system **showed**:
CRUISE (keep speed), CAUTION (ready to brake) or BRAKE. Boxes:

- white: hand-labelled objects, with distance (m), lateral offset (m) and closing speed;
- blue: what the system detected; red (thick): the object the system acted on;
- green (thick): the object the reference acted on.

For each episode, look at the image and decide which label fits best. Write it into the
`verdict` column, exactly as written here:

| verdict | Use when |
|---|---|
| `system_error` | A viewer can see that the system is wrong: an object clearly in our path is not warned about (missed), or the system brakes / warns with nothing in or near our path that would justify it. |
| `benign` | The system and reference differ, but the system's behaviour is acceptable (e.g. Brake instead of Caution for a pedestrian crossing close ahead, a warning for a vehicle passing very close at the side). |
| `reference_artefact` | The reference is wrong and the system is right (e.g. the reference wants a warning for a person on the pavement at a bend). |
| `ambiguous` | You cannot tell from the image, or reasonable people would disagree. |

Take about 1 minute per image. Do not discuss the episodes with the first rater before
you are done. Add a short comment when you are unsure.

## Computing agreement

```bash
python tools/rater_kappa.py study/second_rater/first_rater_verdicts.csv path/to/filled_episodes_to_rate.csv
```

Prints Cohen's kappa over the four categories and over "system_error vs not", the
confusion table and the disagreeing episodes.
