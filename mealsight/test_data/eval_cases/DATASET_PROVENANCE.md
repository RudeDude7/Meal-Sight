# Dataset Provenance

- **Dataset used:** aicook
- **Roboflow URL:** https://universe.roboflow.com/karel-cornelis-q2qqg/aicook-lcv4d
- **License: MIT (confirmed 2026-12-31).**
  - **Author:** Karel Cornelis (Soluco). The dataset was produced as postgraduate groupwork at Erasmus Brussels.
  - **Original dataset:** "aicook", 516 images of ingredients in a fridge (canonical page above).
  - **Evidence:** read from the Roboflow pages by the project owner on 2026-12-31. The fork at
    https://universe.roboflow.com/objectdetectionlearning-4empo/aicook-lcv4d-zzbgs states the MIT licence explicitly on its
    page, and Roboflow's own blog post on the project confirms the author and the 516-image origin. The licence was also
    recorded as MIT in `scripts/fetch_image_dataset.py`, copied from Roboflow's API metadata in August 2026.
  - **What was NOT seen:** the page that states MIT explicitly is a FORK of the original, not the canonical page. The
    canonical page (https://universe.roboflow.com/karel-cornelis-q2qqg/aicook-lcv4d) answers HTTP 403 to automated
    fetches, including the three pages tried on 2026-12-31 (`/dataset/1`, `/model/1`, Universe search), and its own
    licence field has not been read by this project. If someone later wants that field, read it in a browser.
  - **What the licence does and does not settle:** the downloaded files carry no licence text of their own (the export
    readme below is silent). MIT requires the copyright notice to travel with the work, so `NOTICE` at the repository
    root credits Karel Cornelis and links the dataset. Where the underlying photographs originally came from is not
    stated on any page this project has seen.
- **Source image count (full dataset):** 516
- **Classes (30):** apple, banana, beef, blueberries, bread, butter, carrot, cheese, chicken, chicken_breast, chocolate, corn, eggs, flour, goat_cheese, green_beans, ground_beef, ham, heavy_cream, lime, milk, mushrooms, onion, potato, shrimp, spinach, strawberries, sugar, sweet_potato, tomato
- **Download date:** 2026-08-22
- **Images selected for MealSight eval:** 30 (test_data/images/photo_01.jpg .. photo_30.jpg)

## Selection method

Images were ranked by distinct-class count (duplicate boxes of the same class
in one image count once). The 24 highest-diversity
images were selected, plus 6 images with only 1-2 distinct
items, so the eval set isn't all easy cases.

## Known limitations

- These are object-detection labels: they say an item is present, not how many
  units of it there are, and carry no freshness/expiry ground truth.
- Many datasets of this kind (including several fallback candidates) were shot
  in a single fridge with a fixed camera position, so lighting, angle, and
  shelf layout are far less varied than real-world MealSight usage will be.
- Class taxonomies vary a lot across fridge-detection datasets; the
  category mapping in `scripts/fetch_image_dataset.py` (CATEGORY_MAP) was
  written by hand for the classes seen at generation time and should be
  reviewed if a different fallback dataset is ever used.

## Export readme (from Roboflow)

```
aicook - v1 original-images
==============================

This dataset was exported via roboflow.ai on November 23, 2021 at 8:57 AM GMT

It includes 516 images.
Ingredients are annotated in COCO format.

The following pre-processing was applied to each image:
* Auto-orientation of pixel data (with EXIF-orientation stripping)

No image augmentation techniques were applied.
```
