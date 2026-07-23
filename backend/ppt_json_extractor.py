# -*- coding: utf-8 -*-
import io
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE

def extract_slides_json_from_prs(prs: Presentation) -> list:
    slides_data = []
    for i, slide in enumerate(prs.slides):
        slide_data = {
            "slide_number": i + 1,
            "title": f"第 {i+1} 页",
            "shapes": []
        }
        
        # Try to find a title
        if slide.shapes.title and slide.shapes.title.has_text_frame:
            slide_data["title"] = slide.shapes.title.text

        for shape in slide.shapes:
            shape_item = {}
            
            # Position & Size
            if shape.left is not None:
                shape_item["left"] = shape.left.inches
            if shape.top is not None:
                shape_item["top"] = shape.top.inches
            if shape.width is not None:
                shape_item["width"] = shape.width.inches
            if shape.height is not None:
                shape_item["height"] = shape.height.inches
                
            # Text content
            if shape.has_text_frame:
                shape_item["text"] = shape.text
                
                # Extract paragraphs for more detail
                paragraphs = []
                for p in shape.text_frame.paragraphs:
                    p_data = {"text": p.text}
                    if p.font.size is not None:
                        p_data["font_size"] = p.font.size.pt
                    if p.font.bold is not None:
                        p_data["bold"] = p.font.bold
                    if p.font.color and p.font.color.type == 1: # RGB
                        p_data["color"] = f"#{p.font.color.rgb}"
                    paragraphs.append(p_data)
                
                if paragraphs:
                    shape_item["paragraphs"] = paragraphs
                    # Use first paragraph font size as default
                    if "font_size" in paragraphs[0]:
                        shape_item["font_size"] = paragraphs[0]["font_size"]

            # Shape type mapping
            st = shape.shape_type
            if st == MSO_SHAPE_TYPE.AUTO_SHAPE:
                shape_item["shape_type"] = "rectangle" # default fallback
                try:
                    from pptx.enum.shapes import MSO_SHAPE
                    if shape.auto_shape_type == MSO_SHAPE.OVAL:
                        shape_item["shape_type"] = "oval"
                    elif shape.auto_shape_type == MSO_SHAPE.ROUNDED_RECTANGLE:
                        shape_item["shape_type"] = "rounded_rect"
                except Exception:
                    pass
            elif st == MSO_SHAPE_TYPE.PICTURE:
                shape_item["shape_type"] = "image_placeholder"
            elif st == MSO_SHAPE_TYPE.PLACEHOLDER:
                shape_item["shape_type"] = "textbox"
            elif st == MSO_SHAPE_TYPE.TEXT_BOX:
                shape_item["shape_type"] = "textbox"
            else:
                shape_item["shape_type"] = "rectangle"
                
            slide_data["shapes"].append(shape_item)
            
        slides_data.append(slide_data)
        
    return slides_data
