async def safe_edit(message: types.Message, text: str, reply_markup=None, parse_mode="HTML"):
    """Всегда оставляет видео (если оно задано) и меняет только текст/кнопки"""
    banner_id = get_setting("banner_video_id")
    
    if banner_id:
        try:
            # Если видео есть, заменяем медиа на видео с новым текстом
            media = InputMediaVideo(media=banner_id, caption=text, parse_mode=parse_mode)
            await message.edit_media(media=media, reply_markup=reply_markup)
            return
        except TelegramBadRequest as e:
            if "message is not modified" in str(e):
                return
            # Если сообщение не видео, удаляем и отправляем новое с видео
            try: await message.delete()
            except: pass
            await message.answer_video(video=banner_id, caption=text, reply_markup=reply_markup, parse_mode=parse_mode)
            return

    # Если видео нет в БД, шлем просто текст
    try:
        await message.edit_text(text, reply_markup=reply_markup, parse_mode=parse_mode)
    except TelegramBadRequest:
        try: await message.delete()
        except: pass
        await message.answer(text, reply_markup=reply_markup, parse_mode=parse_mode)
